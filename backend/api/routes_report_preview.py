"""Shared editor snapshot for private Word rendering and explicit internal publication."""
from base64 import b64encode
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from backend.api.dependencies import get_report_authoring_service, get_session, get_settings
from backend.api.routes_live_report import CreateReportRevision, InitialReportRevision, write
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring.isolated_preview import IsolatedReportPreview
from backend.application.report_authoring.sample_photos import MAX_BATCH_BYTES, MAX_PHOTO_BYTES


router = APIRouter()


class EquipmentRow(BaseModel, extra='forbid'):
    id: str
    source: Literal['word', 'catalog', 'manual']
    fields: list[str] = Field(min_length=5, max_length=5)


class EquipmentDraft(BaseModel, extra='forbid'):
    expected_revision: int = Field(ge=0)
    expected_sha256: str
    report_ids: list[str] = Field(max_length=1000)
    catalog_sha256: str | None = None
    replace_reviewed: bool = False
    equipment_rows: list[EquipmentRow] | None = Field(default=None, max_length=1000)
    catalog_period: str | None = None


class Photo(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=500)
    content: str | None = Field(default=None, max_length=4 * ((MAX_PHOTO_BYTES + 2) // 3))
    content_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


class NoteText(BaseModel, extra='forbid'):
    id: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=20000)


class ReportNotes(BaseModel, extra='forbid'):
    expected_revision: int = Field(ge=0)
    chapter_id: str
    group_id: str | None = None
    matrix_id: str | None = None
    notes: list[NoteText] = Field(max_length=250)


class Chapter(BaseModel, extra='forbid'):
    kind: Literal['chapter', 'sample', 'group', 'tables', 'equipment', 'revision', 'notes']
    request: dict
    state: Literal['current', 'retained', 'stale', 'inflight', 'missing'] = 'current'
    missing_photos: bool = False
    files: list[Photo] = Field(default_factory=list, max_length=40)

    def validated(self):
        from backend.api.routes_report_chapters import ChapterWrite, GroupPhotoWrite, SampleWrite, TableWrite

        if self.files and self.kind not in ('sample', 'group'):
            raise ValueError('Only sample or group photo edits may contain files.')
        models = dict(notes=ReportNotes, chapter=ChapterWrite, sample=SampleWrite, group=GroupPhotoWrite,
                      tables=TableWrite, equipment=EquipmentDraft)
        raw = self.request.copy()
        if self.kind == 'revision':
            mode = raw.pop('mode', None)
            if mode not in ('initial', 'successor'):
                raise ValueError('Choose a revision type.')
            model = InitialReportRevision if mode == 'initial' else CreateReportRevision
        else:
            model = models[self.kind]
        request = model.model_validate(raw).model_dump(exclude_none=self.kind == 'tables')
        if self.kind == 'equipment' and request['equipment_rows'] is None:
            # Preserve fingerprints for requests from the ID-only editor.
            request.pop('equipment_rows')
            request.pop('catalog_period')
        if self.kind == 'revision':
            request['mode'] = mode
        return dict(kind=self.kind, request=request, files=[f.model_dump(exclude_none=True) for f in self.files])


class WorksheetVersion(BaseModel, extra='forbid'):
    group_id: str
    row_id: str
    step_token: str
    version: int = Field(ge=0)


class UnsavedRow(WorksheetVersion):
    result: str = Field(max_length=20000)
    comment: str = Field(max_length=20000)
    basis: str
    base_result: str
    base_comment: str
    observation: str = ''
    observation_mode: Literal['result', 'separate', ''] | None = None


class EditorSnapshot(BaseModel, extra='forbid'):
    expected_revision: int = Field(ge=0)
    output_id: str | None = None
    output_sha256: str | None = None
    matrix_id: str | None = None
    mode: Literal['working', 'write', 'save']
    action: Literal['none', 'create', 'chapter', 'worksheet', 'photos', 'revision']
    chapters: list[Chapter] = Field(default_factory=list, max_length=50)
    worksheet_versions: list[WorksheetVersion] | None = Field(default=None, max_length=5000)
    worksheet: list[UnsavedRow] = Field(default_factory=list, max_length=5000)
    reason: str = Field(default='', max_length=2000)
    token: str = ''
    plan_id: str = ''
    creation_review: str = ''
    worksheet_review: str = ''

    def snapshot(self, *, checking=False):
        files = [f for c in self.chapters for f in c.files]
        if self.mode != 'save' and any(not f.content and not (checking and f.content_sha256) for f in files):
            raise ValueError('Select the current photo files before previewing.')
        if sum(len(f.content or '') for f in files) > 4 * ((MAX_BATCH_BYTES + 2) // 3 + 40):
            raise ValueError('Preview up to 50 MB of new photos at a time.')
        if self.mode == 'save':
            return self.save_snapshot()
        try:
            chapters = [c.validated() for c in self.chapters]
        except ValidationError as exc:
            raise ValueError('Check the edited chapter fields before previewing.') from exc
        return dict(self.model_dump(exclude={'chapters', 'input_id'}), chapters=chapters)

    def save_snapshot(self):
        if self.action != 'none' or not {'matrix_id', 'output_id', 'output_sha256'} <= self.model_fields_set:
            raise ValueError('Refresh the complete report and check the current file and Matrix.')
        chapters = []
        for chapter in self.chapters:
            try:
                item = chapter.validated()
            except ValueError:
                # Keep the original input in the identity, but never pass an
                # invalid chapter request to a writer or trust a client decision.
                chapters.append(dict(chapter.model_dump(), state='invalid'))
                continue
            chapters.append(dict(item, state=chapter.state, missing_photos=chapter.missing_photos))
        return dict(self.model_dump(exclude={'chapters', 'input_id', 'request_id', 'plan_id', 'receipt_only', 'replan'}), chapters=chapters)


class DraftReceipt(WorksheetVersion):
    request_id: str = Field(min_length=8, max_length=120)


class PreviousPreview(BaseModel, extra='forbid'):
    plan_id: str = Field(pattern=r'^[a-f0-9]{64}$')
    guard: str = Field(min_length=1, max_length=2000000)
    edits: list[DraftReceipt] = Field(max_length=10000)


class SaveRequest(EditorSnapshot):
    replan: PreviousPreview | None = None
    mode: Literal['save']
    receipt_only: bool = Field(default=False, strict=True)
    request_id: str = Field(min_length=8, max_length=120)
    plan_id: str = Field(default='', pattern=r'^(?:[a-f0-9]{64})?$')


class PreviewCheck(EditorSnapshot):
    input_id: str = Field(pattern=r'^[0-9a-f]{64}$')


def preview_service(session=Depends(get_session), settings=Depends(get_settings)):
    from backend.api.routes_report_authoring import get_working_report_preparation

    # Follow the request's configured engine (including isolated test databases).
    # No transaction or file lock is held across the Word call.
    bind = session.get_bind()

    @contextmanager
    def read():
        with Session(bind=bind, autoflush=False) as db:
            yield get_working_report_preparation(get_report_authoring_service(db, settings))

    return IsolatedReportPreview(read)


@router.post('/preview')
def preview_report(project_id: str, request: EditorSnapshot, response: Response, service=Depends(preview_service)):
    from backend.api.routes_report_authoring import _error
    response.headers['Cache-Control'] = 'no-store'
    try:
        result = service.render(project_id, composition=request.snapshot())
        result['content_base64'] = b64encode(result.pop('content')).decode('ascii')
        return result
    except (LookupError, ValueError, OSError, RuntimeError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc


@router.post('/preview/validate')
def validate_preview(project_id: str, request: PreviewCheck, service=Depends(preview_service)):
    from backend.api.routes_report_authoring import _error
    try:
        service.validate(project_id, request.input_id, composition=request.snapshot(checking=True))
        return {'valid': True}
    except (LookupError, ValueError, OSError, RuntimeError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc


@router.post('/save', dependencies=write)
def save_report(project_id: str, request: SaveRequest, response: Response,
                authoring=Depends(get_report_authoring_service), isolated=Depends(preview_service)):
    from backend.api.routes_report_authoring import get_working_report_preparation, _error, _state
    from backend.application.report_authoring.incremental_save import ReceiptMissing, save
    from backend.application.report_authoring.live import ReceiptPending

    response.headers['Cache-Control'] = 'no-store'
    try:
        if request.replan and request.plan_id:
            raise ValueError('Choose the exact preview or recheck current edits, not both.')
        plan, replayed = save(get_working_report_preparation(authoring), isolated.open_preparation, project_id,
                              request.snapshot(), request.request_id, request.plan_id, receipt_only=request.receipt_only,
                              replan=request.replan.model_dump() if request.replan else None)
        return dict(plan=plan, state=_state(authoring, project_id), request_id=request.request_id, replayed=replayed)
    except ReceiptMissing as exc:
        raise HTTPException(409, {'code': 'report_receipt_missing', 'message': str(exc)}) from exc
    except ReceiptPending as exc:
        raise HTTPException(409, {'code': 'report_receipt_pending', 'message': str(exc)}) from exc
    except (LookupError, ValueError, OSError, RuntimeError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc
