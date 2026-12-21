"""Edit actual Word chapter targets and curate reusable chapter patterns."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from fastapi.responses import Response
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field, model_validator

from backend.api.dependencies import get_report_authoring_service
from backend.api.sample_grid import SampleGridState
from backend.api.sample_photo_plan import PhotoPlan
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.routes_report_authoring import _error, _state
from backend.application.report_authoring.chapters import directory, preview_conclusion, save_chapter
from backend.application.report_authoring.methods import method_tables
from backend.application.report_authoring.sample_photos import MAX_BATCH_BYTES, MAX_PHOTO_BYTES
from backend.infrastructure.files.report_authoring_assets import inspect_upload
from backend.infrastructure.files.report_chapter_patterns import ChapterPatterns, candidates
from backend.infrastructure.office.report_authoring.chapters import WordChapters

router = APIRouter(prefix='/api/projects/{project_id}/report-workspace/authoring')
write = [Depends(require_project_folder_write_slot)]
Value = Annotated[str, Field(max_length=20000)]
Row = Annotated[list[Value], Field(min_length=1, max_length=100)]
Rows = Annotated[list[Row], Field(min_length=1, max_length=250)]
Chapter = Literal[1, 2, 3, 4, 5, 6, 7, 8]


class LayoutCell(BaseModel):
    span: int = Field(default=1, ge=1, le=100)
    merge: Literal['continue', 'restart'] | None = None


LayoutRow = Annotated[list[LayoutCell], Field(min_length=1, max_length=100)]
Layout = Annotated[list[LayoutRow], Field(min_length=1, max_length=250)]


def _shape(rows, layout):
    if rows is None and layout is None:
        return
    if rows is None or layout is None or [len(row) for row in rows] != [len(row) for row in layout]:
        raise ValueError('The summary values and table layout must address the same cells.')
    widths = {sum(cell.span for cell in row) for row in layout}
    if len(widths) != 1 or max(widths) > 100:
        raise ValueError('The Word summary table needs consistent column spans.')


class BlockEdit(BaseModel):
    id: str = Field(max_length=100)
    sample_grid: SampleGridState | None = None
    pattern_id: str | None = Field(default=None, max_length=160)
    text: Value | None = None
    paragraphs: list[Value] | None = Field(default=None, max_length=250)
    rows: Rows | None = None
    table_after: Rows | None = None
    layout: Layout | None = None

    @model_validator(mode='after')
    def check_table(self):
        _shape(self.table_after, self.layout)
        if self.paragraphs is not None:
            if self.rows is not None or self.sample_grid is not None or (self.table_after and not self.paragraphs):
                raise ValueError('Select a paragraph to edit its paragraph boundaries.')
            if self.text != '\n'.join(self.paragraphs) or '\r' in self.text:
                raise ValueError('The paragraph structure must match the displayed text.')
        return self


class ScopeStep(BaseModel):
    group_id: str = Field(min_length=1, max_length=200)
    row_id: str = Field(min_length=1, max_length=200)
    step_token: str = Field(min_length=1, max_length=100)


class EvidenceDetails(BaseModel):
    kind: Literal['interim', 'retest', 'measurement']
    cutoff_date: str = Field(default='', max_length=10)
    retest_scope: str = Field(default='', max_length=500)
    change: str = Field(default='', max_length=500)
    source_id: str = Field(default='', max_length=160)
    locator: str = Field(default='', max_length=500)
    rise_relation: Literal['', '≤', '<'] = ''
    airflow_limit: str = Field(default='', max_length=40)
    preconditioning: str = Field(default='', max_length=300)
    preconditioning_origin: Literal['', 'received'] = ''
    sample_ids: list[str] = Field(default_factory=list, max_length=4000)
    received_samples_confirmed: bool = Field(default=False, strict=True)
    result_id: str = Field(default='', max_length=160)


class ConclusionSelection(BaseModel):
    details: EvidenceDetails | None = None
    scope: list[ScopeStep] = Field(min_length=1, max_length=4000)


class ConclusionReview(ConclusionSelection):
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    note: Value = ''


class ConclusionPreview(BaseModel):
    details: EvidenceDetails | None = None
    expected_revision: int = Field(ge=0)
    scope: list[ScopeStep] = Field(min_length=1, max_length=4000)


class MethodSource(BaseModel):
    block_id: str = Field(min_length=1, max_length=100)
    row: int = Field(ge=1)
    columns: list[int] = Field(min_length=1, max_length=4)
    source_name: str = Field(min_length=1, max_length=255)
    source_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    source_title: str = Field(min_length=1, max_length=500)
    source_row: int = Field(ge=1)


class ChapterWrite(BaseModel):
    method_sources: list[MethodSource] = Field(default_factory=list, max_length=1000)
    expected_revision: int = Field(ge=0)
    chapter_id: str = Field(max_length=100)
    edits: list[BlockEdit] = Field(default_factory=list, max_length=250)
    review: ConclusionReview | None = None
    draft_scope: ConclusionSelection | None = None
    header_source_sha256: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


class SampleRowLink(BaseModel):
    row: int = Field(ge=1)
    part: str = Field(min_length=1, max_length=1000)


class SamplePhoto(BaseModel):
    sample_rows: list[SampleRowLink] = Field(default_factory=list, max_length=200)
    target_id: str = Field(min_length=1, max_length=200)
    source_id: str | None = Field(default=None, min_length=1, max_length=100)
    file_index: int | None = Field(default=None, ge=0)
    caption: str = Field(default='', max_length=500)
    group_caption: str = Field(default='', max_length=500)

    @model_validator(mode='after')
    def one_source(self):
        if (self.source_id is None) == (self.file_index is None):
            raise ValueError('Choose one image source per photo.')
        return self


class SampleWrite(ChapterWrite):
    photos: list[SamplePhoto] = Field(default_factory=list, max_length=40)
    photo_plan: PhotoPlan | None = None


class GroupPhotoWrite(BaseModel, extra='forbid'):
    expected_revision: int = Field(ge=0)
    chapter_id: str = Field(min_length=1, max_length=100)
    matrix_id: str = Field(min_length=1, max_length=200)
    group_id: str = Field(min_length=1, max_length=200)
    edits: list[BlockEdit] = Field(default_factory=list, max_length=0)
    photo_plan: PhotoPlan


class Pattern(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    conditions: str = Field(default='', max_length=2000)
    chapter: Chapter
    text: Value
    rows: Rows | None = None
    layout: Layout | None = None
    source_name: str = Field(min_length=1, max_length=255)
    source_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    source_title: str = Field(min_length=1, max_length=200)

    @model_validator(mode='after')
    def check_source(self):
        _shape(self.rows, self.layout)
        if not self.text.strip() or not self.name.strip():
            raise ValueError('Provide the reusable wording and a template name.')
        return self


@router.get('/outputs/{output_id}/chapters')
def read_chapters(project_id: str, output_id: str, expected_revision: int,
                  service=Depends(get_report_authoring_service)):
    try:
        return directory(service, project_id, output_id, expected_revision)
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.post('/outputs/{output_id}/chapters/conclusion-preview')
def draft_conclusion(project_id: str, output_id: str, request: ConclusionPreview, service=Depends(get_report_authoring_service)):
    try:
        return preview_conclusion(service, project_id, output_id, request.expected_revision,
                                  [step.model_dump() for step in request.scope],
                                  request.details.model_dump() if request.details else None)
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


class Position(BaseModel):
    row: int = Field(ge=0, lt=250)
    column: int = Field(ge=0, lt=100)


class TableNote(BaseModel):
    id: str = Field(min_length=1, max_length=160)
    text: Value
    editable: bool
    marker: str = Field(default='', max_length=16)
    links: list[Position] = Field(default_factory=list, max_length=1000)
    pattern_id: str | None = Field(default=None, max_length=160)


class ImageChange(BaseModel):
    id: str = Field(min_length=1, max_length=160)
    row: int = Field(ge=0, le=100)
    editable: bool
    content: str | None = Field(default=None, max_length=28_000_000)


class FigureChange(BaseModel):
    id: str = Field(min_length=1, max_length=160)
    caption: Value
    editable: bool
    images: list[ImageChange] = Field(min_length=1, max_length=40)


class TableEdit(BaseModel):
    text: Value | None = None
    id: str = Field(min_length=1, max_length=100)
    rows: Rows | None = None
    keep: list[Position] = Field(default_factory=list, max_length=1000)
    notes: list[TableNote] | None = Field(default=None, max_length=250)
    figures: list[FigureChange] | None = Field(default=None, max_length=40)


class TableChapter(BaseModel):
    chapter_id: str = Field(min_length=1, max_length=100)
    edits: list[TableEdit] = Field(min_length=1, max_length=20)
    method_sources: list[MethodSource] = Field(default_factory=list, max_length=1000)


class TableWrite(BaseModel):
    expected_revision: int = Field(ge=0)
    chapters: list[TableChapter] = Field(min_length=1, max_length=2)


@router.post('/outputs/{output_id}/chapters/tables', dependencies=write)
def write_tables(project_id: str, output_id: str, request: TableWrite, service=Depends(get_report_authoring_service)):
    from backend.application.report_authoring.tables import save_tables
    try:
        save_tables(service, project_id, output_id, request.model_dump(exclude_none=True))
        return _state(service, project_id)
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.post('/outputs/{output_id}/chapters', dependencies=write)
def write_chapter(project_id: str, output_id: str, request: ChapterWrite, service=Depends(get_report_authoring_service)):
    try:
        save_chapter(service, project_id, output_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


def _sample_request(request, files, *, preview=False):
    change = SampleWrite.model_validate_json(request)
    if (change.review is not None or (change.photos and change.photo_plan is not None)
            or (not preview and not change.photos and change.photo_plan is None)
            or len(files) > (40 if change.photo_plan is not None else len(change.photos))):
        raise ValueError('Submit only sample edits and their selected images.')
    return change.model_dump(), _photo_files(files)


def _photo_files(files):
    uploads = []
    remaining = MAX_BATCH_BYTES
    for file in files:
        content = file.file.read(min(MAX_PHOTO_BYTES, remaining) + 1)
        if len(content) > min(MAX_PHOTO_BYTES, remaining):
            raise ValueError('Use photos up to 20 MB each and 50 MB in total.')
        remaining -= len(content)
        uploads.append((file.filename or '', content))
    return uploads


@router.post('/outputs/{output_id}/chapters/group-photos', dependencies=write)
def write_group_photos(project_id: str, output_id: str, request: str = Form(...),
                       files: list[UploadFile] = File(default=[]), service=Depends(get_report_authoring_service)):
    try:
        change = GroupPhotoWrite.model_validate_json(request)
        if len(files) > 40:
            raise ValueError('Select up to 40 photographs at a time.')
        save_chapter(service, project_id, output_id, change.model_dump(), files=_photo_files(files))
        return _state(service, project_id)
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.post('/outputs/{output_id}/chapters/sample-preview')
def preview_samples(project_id: str, output_id: str, request: str = Form(...),
                    files: list[UploadFile] = File(default=[]), service=Depends(get_report_authoring_service)):
    from backend.application.report_authoring.sample_preview import preview_samples_pdf
    try:
        change, uploads = _sample_request(request, files, preview=True)
        content, page = preview_samples_pdf(service, project_id, output_id, change, uploads)
        return Response(content, media_type='application/pdf', headers={
            'Cache-Control': 'no-store', 'Content-Disposition': f'inline; filename="Samples-page-{page or 0}.pdf"'})
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.post('/outputs/{output_id}/chapters/samples', dependencies=write)
def write_samples(project_id: str, output_id: str, request: str = Form(...),
                  files: list[UploadFile] = File(default=[]), service=Depends(get_report_authoring_service)):
    try:
        change, uploads = _sample_request(request, files)
        save_chapter(service, project_id, output_id, change, files=uploads)
        return _state(service, project_id)
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc


@router.get('/chapter-patterns')
def list_patterns(project_id: str, chapter: int, service=Depends(get_report_authoring_service)):
    try:
        service.project_context(project_id)
        return ChapterPatterns(service.assets.root).list(chapter)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/chapter-patterns', dependencies=write)
def add_pattern(project_id: str, pattern: Pattern, service=Depends(get_report_authoring_service)):
    try:
        service.project_context(project_id)
        return ChapterPatterns(service.assets.root).save(pattern.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/chapter-patterns/inspect')
def inspect_patterns(project_id: str, chapter: int = Form(...), files: list[UploadFile] = File(...),
                     service=Depends(get_report_authoring_service)):
    try:
        service.project_context(project_id)
        if chapter not in (1, 2, 3, 4, 5, 6, 7, 8) or not 1 <= len(files) <= 20:
            raise ValueError('Choose up to 20 historical Word reports and one editable chapter.')
        found, seen, total = [], set(), 0
        with TemporaryDirectory(prefix='connlab-chapter-pattern-') as folder:
            path = Path(folder) / 'history.docx'
            for file in files:
                filename = file.filename or ''
                if not filename.lower().endswith('.docx'):
                    raise ValueError('Choose Word .docx reports.')
                data = file.file.read(50*1024*1024+1)
                total += len(data)
                if total > 120*1024*1024:
                    raise ValueError('Choose historical reports totaling up to 120 MB.')
                inspect_upload(filename, data, 'evidence', '')
                path.write_bytes(data)
                chapters = WordChapters().inspect(path, method_sources=chapter == 5)
                checksum = sha256(data).hexdigest()
                options = list(candidates(chapters, filename, checksum, chapter))
                if chapter == 5:
                    options.extend(method_tables(chapters, filename, checksum))
                for item in options:
                    key = (item.get('kind'), item['text'], str(item['rows']), str(item['layout']),
                           checksum if item.get('kind') == 'method_table' else None)
                    if key not in seen:
                        found.append(item)
                        seen.add(key)
        return found
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        raise _error(exc) from exc
