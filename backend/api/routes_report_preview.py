"""Shared editor snapshot for private Word rendering and explicit internal publication."""
import asyncio
from base64 import b64encode
from contextlib import contextmanager
from threading import Event
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from backend.api.dependencies import get_report_authoring_service, get_session, get_settings
from backend.api.routes_live_report import CreateReportRevision, InitialReportRevision, write
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring.isolated_preview import IsolatedReportPreview
from backend.application.report_authoring.sample_photos import MAX_BATCH_BYTES, MAX_PHOTO_BYTES
from backend.shared.office_trace import environment, event, phase, trace_scope


class ReportTraceRoute(APIRoute):
    """Cover dependency and payload errors as well as final response serialization."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def traced(request):
            save = self.name == 'save_report'
            identifier = uuid4().hex
            header = 'X-Operation-ID' if save else 'X-Preview-ID'
            context = dict(operation='report_save', operation_id=identifier) if save else dict(
                operation=self.name, preview_id=identifier)
            with trace_scope(channel='report_preview', **context):
                start = perf_counter()
                event('request_received', environment=await run_in_threadpool(environment))
                try:
                    response = await handler(request)
                except BaseException as exc:
                    if isinstance(exc, RequestValidationError):
                        event('request_input', status='failed', error=type(exc).__name__)
                    event('api_response', status='failed', error=type(exc).__name__,
                          status_code=getattr(exc, 'status_code', None),
                          elapsed_ms=round((perf_counter() - start) * 1000, 2))
                    if isinstance(exc, HTTPException):
                        exc.headers = {**(exc.headers or {}), header: identifier}
                    raise
                response.headers[header] = identifier
                event('api_response', status='passed', status_code=response.status_code,
                      elapsed_ms=round((perf_counter() - start) * 1000, 2))
                return response
        return traced


router = APIRouter(route_class=ReportTraceRoute)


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
        if self.kind == 'chapter' and (self.request.get('photos') or self.request.get('photo_plan') is not None):
            raise ValueError('Submit photo changes with their sample or group edit.')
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


class EditorView(EditorSnapshot):
    # Display annotations must never enter a persisted save request.
    current_content: bool = Field(default=False, strict=True)

    def snapshot(self, *, checking=False):
        snapshot = super().snapshot(checking=checking)
        if not self.current_content:
            snapshot.pop('current_content', None)
        elif self.mode != 'save':
            raise ValueError('Preview current content from the complete editor.')
        return snapshot


class PreviewCheck(EditorView):
    input_id: str = Field(pattern=r'^[0-9a-f]{64}$')


def preview_service(session=Depends(get_session), settings=Depends(get_settings)):
    from backend.api.routes_report_authoring import get_working_report_preparation

    # Follow the request's configured engine (including isolated test databases).
    # No transaction or file lock is held across the Word call.
    bind = session.get_bind()

    @contextmanager
    def read():
        with Session(bind=bind, autoflush=False) as db:
            authoring = get_report_authoring_service(db, settings)
            try:
                yield get_working_report_preparation(authoring)
            finally:
                authoring.assets.close()

    return IsolatedReportPreview(read)


async def _watch_disconnect(http, cancel):
    # FastAPI has already consumed the request body. An aborted fetch now
    # reaches the same Event observed by composition and the owned Word worker.
    try:
        while True:
            if (await http.receive())['type'] == 'http.disconnect':
                event('client_disconnected')
                cancel.set()
                return
    except Exception as exc:
        event('disconnect_monitor', status='failed', error=type(exc).__name__)


def _render_preview(project_id, request, service, cancel):
    with phase('request_input', preview_composition_mode=request.mode):
        composition = request.snapshot()
    result = service.render(project_id, composition=composition, cancel=cancel)
    with phase('encode_pdf'):
        result['content_base64'] = b64encode(result.pop('content')).decode('ascii')
    return result


@router.post('/preview')
async def preview_report(project_id: str, request: EditorView, http: Request,
                         response: Response, service=Depends(preview_service)):
    from backend.api.routes_report_authoring import _error
    response.headers['Cache-Control'] = 'no-store'
    cancel = Event()
    watcher = asyncio.create_task(_watch_disconnect(http, cancel))
    try:
        return await run_in_threadpool(_render_preview, project_id, request, service, cancel)
    except asyncio.CancelledError:
        cancel.set()
        raise
    except (LookupError, ValueError, OSError, RuntimeError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


@router.post('/preview/validate')
def validate_preview(project_id: str, request: PreviewCheck, service=Depends(preview_service)):
    from backend.api.routes_report_authoring import _error
    try:
        with phase('validate_input', input_id=request.input_id):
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
        with phase('request_input'):
            if request.replan and request.plan_id:
                raise ValueError('Choose the exact preview or recheck current edits, not both.')
            editor = request.snapshot()
        with phase('save_report', receipt_only=request.receipt_only, replan=bool(request.replan)):
            plan, replayed = save(get_working_report_preparation(authoring), isolated.open_preparation, project_id,
                                  editor, request.request_id, request.plan_id, receipt_only=request.receipt_only,
                                  replan=request.replan.model_dump() if request.replan else None)
            event('report_plan', action=plan.get('action'), input_id=plan.get('input_id'), replayed=replayed,
                  word_changed=plan.get('word_changed'), candidate_document_sha256=plan.get('document_sha256'))
        return dict(plan=plan, state=_state(authoring, project_id), request_id=request.request_id, replayed=replayed)
    except ReceiptMissing as exc:
        raise HTTPException(409, {'code': 'report_receipt_missing', 'message': str(exc)}) from exc
    except ReceiptPending as exc:
        raise HTTPException(409, {'code': 'report_receipt_pending', 'message': str(exc)}) from exc
    except (LookupError, ValueError, OSError, RuntimeError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc
