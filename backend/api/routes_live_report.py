"""Project Word operations. Clients identify versions, never filesystem paths."""
from datetime import date
import logging
from typing import Literal
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_report_authoring_service, get_session, get_settings
from backend.api.report_authoring_schemas import ProjectInformationPreview
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.infrastructure.office.office_protected_document_gateway import OfficeProtectedDocumentError

router = APIRouter(prefix='/live')
write = [Depends(require_project_folder_write_slot)]
errors = (LookupError, ValueError, OSError, CurrentReportFileConflictError)


def require_legacy_report(project_id: str, session=Depends(get_session)):
    if ReportAuthoringRepository(session).get(project_id).live is not None:
        raise HTTPException(409, 'This project uses Report Workbench. Refresh it and edit the current report there.')


class VersionAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    output_id: str = ''
    creation_review: str = Field(default='', max_length=64)
    worksheet_review: str = Field(default='', pattern=r'^(?:[a-f0-9]{64})?$')
    replace_sha256: str = Field(default='', pattern=r'^(?:[a-f0-9]{64})?$')


@router.get('/status')
def status(project_id: str, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    try:
        return service.live.status(service.repository.get(project_id))
    except errors as exc:
        raise _error(exc) from exc


@router.post('/sync', dependencies=write)
def sync(project_id: str, service=Depends(get_report_authoring_service), internal: bool = False):
    from .routes_report_authoring import _state, _error
    try:
        if internal:
            from .routes_report_authoring import get_working_report_preparation
            from backend.application.report_authoring.internal_state import open_internal
            pending = open_internal(get_working_report_preparation(service), project_id)
            if pending:
                state, context = service.state(project_id)
                return dict(project_id=project_id, revision=state.revision, live=pending, context=context,
                            sources=[], outputs=[], results=[], mappings=[], customer_outputs=[],
                            applied_result_ids=[], assembly_plan=None, delivery=None, base_source_id=None)
        else:
            service.live.sync(project_id)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


class RevisionSource(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    expected_revision: int = Field(ge=0)
    output_id: str = Field(min_length=1)
    revision_level: str | None = Field(default=None, pattern=r'^[A-Za-z]+$')


class CreateReportRevision(RevisionSource):
    preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    affected_pages: str = Field(min_length=1, max_length=120, pattern=r'^[^\r\n\t]+$')
    description: str = Field(min_length=1, max_length=2000)
    revision_date: date
    dates_tested: str | None = Field(default=None, max_length=500)


class CurrentReportSelection(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    expected_revision: int = Field(ge=0)
    output_id: str = Field(min_length=1)


class ReleaseRow(CurrentReportSelection):
    revision_level: str = Field(pattern=r'^[A-Z]+$')


class ArchiveReportRevision(ReleaseRow):
    preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


@router.post('/revision/archive/preview')
def preview_revision_archive(project_id: str, request: ReleaseRow, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    from backend.application.report_authoring.revision_archive import preview
    try:
        return preview(service, project_id, **request.model_dump())
    except errors as exc:
        raise _error(exc) from exc


@router.post('/revision/archive', dependencies=write)
def archive_revision(project_id: str, request: ArchiveReportRevision, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error
    from backend.application.report_authoring.revision_archive import archive
    try:
        archive(service, project_id, request.model_dump())
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


class DraftName(CurrentReportSelection):
    title: str = Field(min_length=1, max_length=255, pattern=r'^[^\r\n\t]+$')


@router.post('/draft-name', dependencies=write)
def draft_name(project_id: str, request: DraftName, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error
    from backend.application.report_authoring.first_report import set_draft_name
    try:
        set_draft_name(service, project_id, request.expected_revision, request.output_id, request.title)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


class InitialReportRevision(CurrentReportSelection):
    description: str = Field(min_length=1, max_length=2000)
    revision_date: date


@router.post('/revision/preview')
def preview_revision(project_id: str, request: RevisionSource, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    from backend.application.report_authoring.revision import preview
    try:
        return preview(service, project_id, request.expected_revision, request.output_id,
                       revision_level=request.revision_level)
    except errors as exc:
        raise _error(exc) from exc


@router.post('/revision/create', dependencies=write)
def create_revision(project_id: str, request: CreateReportRevision, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error
    from backend.application.report_authoring.revision import create
    try:
        create(service, project_id, request.model_dump())
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


@router.post('/revision/initial', dependencies=write)
def update_initial_revision(project_id: str, request: InitialReportRevision, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error
    from backend.application.report_authoring.revision import update_initial
    try:
        update_initial(service, project_id, request.model_dump())
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


@router.post('/revision/draft')
def export_draft(project_id: str, request: CurrentReportSelection,
                 service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    from backend.application.report_authoring.revision import download_draft
    try:
        name, word = download_draft(service, project_id, request.expected_revision, request.output_id)
        return _word_download(name, word)
    except OfficeProtectedDocumentError as exc:
        raise _error(ValueError(str(exc))) from exc
    except errors as exc:
        raise _error(exc) from exc


def _word_download(name, word):
    return Response(word, media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name, safe='')}",
                             'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})


@router.get('/interim-preview/{preview_sha256}/{role}')
def interim_preview_file(project_id: str, role: Literal['internal', 'customer'],
                         preview_sha256: str = Path(pattern=r'^[a-f0-9]{64}$'),
                         expected_revision: int = Query(ge=0), service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    try:
        return _word_download(*service.delivery.interim_preview_file(project_id, expected_revision, role, preview_sha256))
    except errors as exc:
        raise _error(exc) from exc


class PickSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)


def _pick_document(request: PickSource, session=Depends(get_session), settings=Depends(get_settings)):
    from sqlalchemy.orm import Session
    from .routes_project_library import get_configured_library
    from backend.application.test_report_template_resource import resolve_test_report_template_path
    from backend.infrastructure.files.windows_project_folder_dialog import pick_report_source
    from backend.infrastructure.storage.repositories import ExternalResourceRepository

    # Release the catalog read before waiting for the operator. The write guard
    # and the revision check run only after the native dialog returns.
    with Session(session.get_bind()) as reader:
        roots = get_configured_library(reader, settings).store.roots
        directories = [path for _, path, enabled in roots if enabled]
        try:
            approved = resolve_test_report_template_path(ExternalResourceRepository(reader))
        except (ValueError, OSError):
            pass  # Fall back to the configured Library roots.
        else:
            directories.insert(0, approved.parent)
    try:
        return request.expected_revision, pick_report_source(directories)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        logging.getLogger(__name__).exception('Report template selection failed')
        raise HTTPException(503, 'Cannot select or read the report. Check access or use More tools → Advanced import.') from exc


@router.post('/pick-source')
def pick_source(project_id: str, selection=Depends(_pick_document), guard=Depends(require_project_folder_write_slot),
                service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error, get_working_report_preparation
    revision, document = selection
    if document is None:
        return None
    try:
        result = get_working_report_preparation(service).picked_template_preview(project_id, revision, *document)
        return {**result, 'state': _state(service, project_id)}
    except errors as exc:
        raise _error(exc) from exc


class TemplateWordPreview(ProjectInformationPreview):
    mode: Literal['standard', 'similar']
    initialize: Literal[True] = True
    preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


@router.post('/preview-template')
def preview_template(project_id: str, request: TemplateWordPreview, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error, get_working_report_preparation
    try:
        get_working_report_preparation(service).open_template_preview(project_id, request)
        return {'status': 'opened'}
    except errors as exc:
        raise _error(exc) from exc


@router.post('/{action}', dependencies=write)
def version_action(project_id: str, action: Literal['begin','create','migrate','folder','backup','preview','restore'],
                   request: VersionAction, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error, get_working_report_preparation
    from backend.application.report_authoring.first_report import begin, ReportStart
    try:
        if action == 'begin':
            begin(get_working_report_preparation(service), project_id, ReportStart(request.expected_revision))
        elif action == 'create':
            service.live.create(project_id, request.expected_revision, request.creation_review, request.replace_sha256,
                                request.worksheet_review)
        else:
            service.live.action(project_id, action, request.expected_revision, request.output_id)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc
