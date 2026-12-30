"""Explicit transfer and output operations for the independent report editor."""
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_report_authoring_service
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring import internal_output, internal_state, internal_transfer, version_comparison
from backend.application.report_authoring.current_projection import OutputStepReview, OutputView
from backend.application.report_authoring.live import ReceiptPending
from backend.shared.office_trace import phase, trace_scope

from .routes_report_preview import WorksheetVersion, preview_service

router = APIRouter(prefix='/live')
write = [Depends(require_project_folder_write_slot)]
Service = Annotated[object, Depends(get_report_authoring_service)]


class Version(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)


class Destination(Version):
    current_content: bool = Field(default=False, strict=True)
    worksheet_versions: list[WorksheetVersion] | None = Field(default=None, max_length=5000)

    def view(self, isolated):
        if self.current_content:
            versions = self.worksheet_versions
            return OutputView(isolated.open_preparation, None if versions is None else [r.model_dump() for r in versions])
        if self.worksheet_versions is not None:
            raise ValueError('Use the current report when specifying worksheet entries.')
        return None


class Generation(Destination):
    request_id: UUID
    replace_sha256: str = Field('', pattern='^(?:[a-f0-9]{64})?$')
    existing_file_action: Literal['overwrite', 'archive'] | None = None
    receipt_only: bool = False
    target_review: str = Field('', max_length=64)


class Selection(Version):
    choice: Literal['retained', 'project', 'template']
    file_name: str = Field('', max_length=512)
    sha256: str = Field('', pattern='^(?:[a-f0-9]{64})?$')
    review: str = Field('', max_length=64)


class Restore(Version):
    revision: int = Field(ge=0)


def _run(service, project, operation, *, read=False):
    from .routes_report_authoring import _error, _state
    try:
        value = operation()
        return value if read else _state(service, project)
    except OutputStepReview as exc:
        raise HTTPException(409, dict(code='report_step_review', message=str(exc),
                                      project_id=project, **exc.target)) from exc
    except internal_output.GenerationReview as exc:
        raise HTTPException(409, dict(code='report_generation_review', message=str(exc))) from exc
    except internal_output.GenerationMissing as exc:
        raise HTTPException(409, dict(code='report_generation_missing', message=str(exc))) from exc
    except internal_transfer.SavedDraftUnavailable as exc:
        raise HTTPException(409, dict(code='saved_draft_unavailable', message=str(exc))) from exc
    except ReceiptPending as exc:
        raise HTTPException(503, str(exc)) from exc
    except (LookupError, ValueError, OSError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc


@router.post('/inspect-output', dependencies=write)
def inspect_output(project_id: str, request: Destination, service: Service, isolated=Depends(preview_service)):
    return _run(service, project_id, lambda:internal_output.inspect(
        service.live, project_id, request.expected_revision, view=request.view(isolated)), read=True)


@router.post('/generate', dependencies=write)
def generate(project_id: str, request: Generation, service: Service, isolated=Depends(preview_service)):
    def publish():
        with trace_scope(channel='report_generation', operation_id=str(request.request_id)):
            with phase('report_output_generation'):
                return internal_output.generate(service.live, project_id, request.expected_revision,
                    str(request.request_id), request.replace_sha256, request.receipt_only,
                    request.target_review, request.existing_file_action, view=request.view(isolated))

    state = _run(service, project_id, publish)
    state['live']['checked_generation_id'] = str(request.request_id)
    return state


@router.post('/restore-draft', dependencies=write)
def restore(project_id: str, request: Restore, service: Service):
    return _run(service, project_id, lambda:internal_state.restore(
        service.live, project_id, request.expected_revision, request.revision))


@router.get('/compare-version')
def compare_version(project_id: str, service: Service, expected_revision: Annotated[int, Query(ge=0)],
                    revision: Annotated[int, Query(ge=0)]):
    return _run(service, project_id, lambda:version_comparison.compare(
        service.live, project_id, expected_revision, revision), read=True)


def _transfer(service, project, preview, *, resume=False, **values):
    from .routes_report_authoring import get_working_report_preparation

    def transfer():
        mode = 'resume' if resume else ('review' if preview else 'confirm')
        with trace_scope(channel='report_migration', operation_id=uuid4().hex,
                         source_mode=values['choice'], mode=mode):
            with phase('report_content_transfer'):
                return internal_transfer.transfer(get_working_report_preparation(service), project,
                                                  preview=preview, resume=resume, **values)

    return _run(service, project, transfer, read=preview)


@router.post('/migration-preview', dependencies=write)
def preview_transfer(project_id: str, request: Selection, service: Service):
    return _transfer(service, project_id, True, **request.model_dump())


@router.post('/adopt-internal', dependencies=write)
def adopt(project_id: str, request: Selection, service: Service):
    return _transfer(service, project_id, False, **request.model_dump())


@router.post('/resume-saved-draft', dependencies=write)
def resume_saved_draft(project_id: str, request: Version, service: Service):
    return _transfer(service, project_id, False, resume=True, choice='retained', **request.model_dump())


def _upload(service, project, revision, file, replacing, preview, review=''):
    limit = 50 * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, 'The selected report exceeds the 50 MB import limit. The original is unchanged.')
    return _transfer(service, project, preview, expected_revision=revision, choice='published',
                     upload=data, file_name=file.filename or '', replacing=replacing, review=review)


@router.post('/import-preview', dependencies=write)
def import_preview(project_id: str, service: Service, expected_revision: int = Form(...),
                   file: UploadFile = File(...), replace: bool = Form(False)):
    return _upload(service, project_id, expected_revision, file, replace, True)


@router.post('/import-report', dependencies=write)
def import_report(project_id: str, service: Service, expected_revision: int = Form(...),
                  file: UploadFile = File(...), replace: bool = Form(False), review: str = Form(...)):
    return _upload(service, project_id, expected_revision, file, replace, False, review)
