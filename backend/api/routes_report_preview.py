"""Request-only editor snapshots. No write dependency, document retention or live sync."""
from base64 import b64encode
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from backend.api.dependencies import get_report_authoring_service, get_session, get_settings
from backend.api.routes_live_report import CreateReportRevision, InitialReportRevision
from backend.application.report_authoring.isolated_preview import IsolatedReportPreview
from backend.application.report_authoring.sample_photos import MAX_BATCH_BYTES, MAX_PHOTO_BYTES


router = APIRouter()


class EquipmentDraft(BaseModel, extra='forbid'):
    expected_revision: int = Field(ge=0)
    expected_sha256: str
    report_ids: list[str] = Field(max_length=1000)
    catalog_sha256: str | None = None
    replace_reviewed: bool = False


class Photo(BaseModel, extra='forbid'):
    name: str = Field(min_length=1, max_length=500)
    content: str | None = Field(default=None, max_length=4 * ((MAX_PHOTO_BYTES + 2) // 3))
    content_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


class Chapter(BaseModel, extra='forbid'):
    kind: Literal['chapter', 'sample', 'group', 'tables', 'equipment', 'revision']
    request: dict
    files: list[Photo] = Field(default_factory=list, max_length=40)

    def validated(self):
        from backend.api.routes_report_chapters import ChapterWrite, GroupPhotoWrite, SampleWrite, TableWrite

        if self.files and self.kind not in ('sample', 'group'):
            raise ValueError('Only sample or group photo edits may contain files.')
        models = dict(chapter=ChapterWrite, sample=SampleWrite, group=GroupPhotoWrite,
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
        if self.kind == 'revision':
            request['mode'] = mode
        return dict(kind=self.kind, request=request, files=[f.model_dump(exclude_none=True) for f in self.files])


class UnsavedRow(BaseModel, extra='forbid'):
    group_id: str
    row_id: str
    step_token: str
    version: int = Field(ge=0)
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
    mode: Literal['working', 'write']
    action: Literal['none', 'create', 'chapter', 'worksheet', 'photos', 'revision']
    chapters: list[Chapter] = Field(default_factory=list, max_length=50)
    worksheet: list[UnsavedRow] = Field(default_factory=list, max_length=5000)
    reason: str = Field(default='', max_length=2000)
    token: str = ''
    plan_id: str = ''
    creation_review: str = ''
    worksheet_review: str = ''

    def snapshot(self, *, checking=False):
        files = [f for c in self.chapters for f in c.files]
        if any(not f.content and not (checking and f.content_sha256) for f in files):
            raise ValueError('Select the current photo files before previewing.')
        if sum(len(f.content or '') for f in files) > 4 * ((MAX_BATCH_BYTES + 2) // 3 + 40):
            raise ValueError('Preview up to 50 MB of new photos at a time.')
        try:
            chapters = [c.validated() for c in self.chapters]
        except ValidationError as exc:
            raise ValueError('Check the edited chapter fields before previewing.') from exc
        return dict(self.model_dump(exclude={'chapters', 'input_id'}), chapters=chapters)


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
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.post('/preview/validate')
def validate_preview(project_id: str, request: PreviewCheck, service=Depends(preview_service)):
    from backend.api.routes_report_authoring import _error
    try:
        service.validate(project_id, request.input_id, composition=request.snapshot(checking=True))
        return {'valid': True}
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc
