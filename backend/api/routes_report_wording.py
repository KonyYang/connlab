"""Local library for reviewed project wording and historical Word candidates."""
from datetime import datetime
import logging
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.api.dependencies import get_report_authoring_service
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.routes_report_authoring import _error
from backend.api.routes_report_purpose import get_patterns
from backend.api.routes_report_candidates import candidates
from backend.application.report_authoring.conclusion_templates import editable
from backend.application.report_authoring.purpose_transfer import MAX_BYTES, encode_package, export_package
from backend.application.report_authoring.wording import preview_template
from backend.infrastructure.files.report_wording import WordingLibrary
from backend.infrastructure.files.report_wording_import import WordingImport, inspect_purpose

router = APIRouter(prefix='/api/projects/{project_id}/report-workspace/authoring/wording')
logger = logging.getLogger(__name__)
write = [Depends(require_project_folder_write_slot)]
Chapter = Literal[1, 2]
Digest = Annotated[str, Field(pattern='^[a-f0-9]{64}$')]
Text = Annotated[str, Field(max_length=20000)]


class Proposal(BaseModel):
    chapter: Chapter
    version_of: str | None = Field(default=None, min_length=1, max_length=64)
    text: Text
    scenario: str = Field(default='auto', max_length=60)
    values: dict[str, Text] = Field(default_factory=dict, max_length=40)


class ReusableText(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: Text
    scenario: str = Field(min_length=1, max_length=60)


class Template(ReusableText):
    chapter: Chapter
    auto_name: bool = False
    version_of: str | None = Field(default=None, min_length=1, max_length=64)
    preferred: bool | None = None


class Status(BaseModel):
    chapter: Chapter
    action: Literal['archive', 'restore', 'undo_archive', 'prefer', 'unprefer', 'enable']


class Snapshot(BaseModel):
    digest: Digest
    location: str = Field(min_length=1, max_length=2048)


class Decision(BaseModel):
    chapter: Chapter
    digests: list[Digest] = Field(min_length=1, max_length=1000)
    candidate: ReusableText | None


def library(project_id: str, service=Depends(get_report_authoring_service)):
    try:
        context = service.project_context(project_id)
        yield WordingLibrary(service.assets.root, project_label=context.get('dl_number', ''))
    except (LookupError, ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
        raise _error(exc) from exc


@router.get('')
def active(chapter: int = Query(ge=1, le=2), store: WordingLibrary = Depends(library)):
    return [editable(item) for item in store.list(chapter)]


@router.get('/purpose-templates/export')
def export_purpose_templates(store: WordingLibrary = Depends(library)):
    return _download('Purpose', store.export_purpose())


def _download(name, package):
    filename = datetime.now().strftime(f'ConnLab-{name}-%Y%m%d-%H%M%S.json')
    return Response(encode_package(package), media_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"', 'Cache-Control': 'no-store'})


@router.post('/purpose-templates/preview')
def preview_purpose_templates(file: UploadFile = File(...), store: WordingLibrary = Depends(library)):
    return store.import_purpose(file.file.read(MAX_BYTES + 1))


@router.post('/purpose-templates/import', dependencies=write)
def import_purpose_templates(token: str = Form(..., pattern='^[a-f0-9]{64}$'), file: UploadFile = File(...),
                             store: WordingLibrary = Depends(library)):
    return store.import_purpose(file.file.read(MAX_BYTES + 1), token=token)


@router.get('/conclusion-templates/export')
def export_conclusion_templates(store: WordingLibrary = Depends(library)):
    return _download('Conclusions', export_package(store.list(2), 2))


@router.post('/conclusion-templates/preview')
def preview_conclusion_templates(file: UploadFile = File(...), store: WordingLibrary = Depends(library)):
    return store.import_templates(2, file.file.read(MAX_BYTES + 1))


@router.post('/conclusion-templates/import', dependencies=write)
def import_conclusion_templates(token: str = Form(..., pattern='^[a-f0-9]{64}$'), file: UploadFile = File(...),
                                store: WordingLibrary = Depends(library)):
    return store.import_templates(2, file.file.read(MAX_BYTES + 1), token=token)


@router.get('/history')
def history(store: WordingLibrary = Depends(library)):
    return WordingImport(store).purposes()


@router.get('/history/index')
def indexed_purposes(project_id: str, query: str = Query('', max_length=256),
                     offset: int = Query(0, ge=0), service=Depends(candidates)):
    try:
        return service.purposes(project_id, query, offset)
    except (LookupError, ValueError, OSError, sqlite3.Error) as exc:
        raise _error(exc) from exc


@router.post('/history/inspect')
def temporary_purpose(file: UploadFile = File(...), _store: WordingLibrary = Depends(library)):
    return inspect_purpose(file.filename or '', file.file.read(50 * 1024 * 1024 + 1))


@router.get('/manage')
def manage(chapter: int = Query(ge=1, le=2), store: WordingLibrary = Depends(library),
           _legacy=Depends(get_patterns)):
    return [editable(item) for item in store.manage(chapter)]


@router.post('/preview')
def preview(data: Proposal, store: WordingLibrary = Depends(library)):
    return preview_template(data.chapter, data.text, data.scenario, data.values, store.list(data.chapter),
                            version_of=data.version_of)


@router.post('', dependencies=write)
def save(project_id: str, data: Template, store: WordingLibrary = Depends(library)):
    return editable(store.save(data.model_dump(), project_id=project_id))


@router.post('/{identifier}/status', dependencies=write)
def change_status(identifier: str, data: Status, store: WordingLibrary = Depends(library)):
    return editable(store.change(data.chapter, identifier, data.action))


@router.post('/scan', dependencies=write)
def scan(files: Annotated[list[Snapshot], Field(min_length=1, max_length=20)],
         store: WordingLibrary = Depends(library)):
    reader = WordingImport(store)
    results = []
    for file in files:
        try:
            results.append(reader.lookup(file.digest, file.location))
        except ValueError as exc:
            results.append(dict(location=file.location, error=str(exc)))
    return results


@router.post('/inspect', dependencies=write)
def inspect(files: list[UploadFile] = File(...), locations: list[str] = Form(...),
            store: WordingLibrary = Depends(library)):
    if not 1 <= len(files) <= 20 or len(files) != len(locations):
        raise ValueError('Choose up to 20 Word files and one relative name per file.')
    reader = WordingImport(store)
    results = []
    remaining = 120 * 1024 * 1024
    for file, location in zip(files, locations):
        try:
            content = file.file.read(max(0, min(remaining, 50 * 1024 * 1024)) + 1)
            remaining -= len(content)
            if remaining < 0:
                raise ValueError('Select up to 120 MB of Word reports per batch.')
            results.append(reader.inspect(location, content))
        except ValueError as exc:
            results.append(dict(location=location, error=str(exc)))
        except Exception:
            # Third-party package readers expose multiple exception families for damaged parts.
            # Keep a diagnostic while allowing the other reports in the batch to finish.
            logger.exception('Cannot inspect historical report %r', location)
            results.append(dict(location=location, error='Cannot read this file. Check the Word copy and retry.'))
    return results


@router.post('/review', dependencies=write)
def review(data: Decision, store: WordingLibrary = Depends(library)):
    return WordingImport(store).review(data.chapter, data.digests,
                                       data.candidate.model_dump() if data.candidate else None)
