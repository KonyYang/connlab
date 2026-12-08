"""Project-independent file tools for safe local downloads."""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from lxml.etree import XMLSyntaxError
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from backend.api.dependencies import (
    get_settings,
    get_standalone_report_header,
    get_test_report_template_resource_store,
    get_tools_customer_report_job_service,
    get_tools_service,
    get_tools_equipment_report_service,
)
from backend.application.tools_customer_report_job_service import (
    ToolsCustomerReportJobService,
)
from backend.application.test_report_template_resource import (
    TestReportTemplateResourceError,
    resolve_customer_report_template_path,
)
from backend.application.tools_service import ToolsError, ToolsService
from backend.application.tools_equipment_report_service import ToolsEquipmentReportService
from backend.application.report_authoring.standalone_header import StandaloneReportHeader
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.office_protected_document_gateway import OfficeProtectedDocumentError
from backend.shared.config import Settings
from backend.api.routes_tools_folder_encryption import router as folder_encryption_router


router = APIRouter(prefix="/api/tools", tags=["tools"])
router.include_router(folder_encryption_router)
logger = logging.getLogger(__name__)


class CustomerReportJobResponse(BaseModel):
    operation_id: str
    status: Literal["queued", "running", "completed", "failed"]
    stage: str
    elapsed_seconds: float
    message: str | None
    file_name: str | None = None
    saved_path: str | None = None
    backup_path: str | None = None
    notices: list[str] = Field(default_factory=list)


@router.post(
    "/customer-report/jobs",
    response_model=CustomerReportJobResponse,
    status_code=202,
)
def start_customer_report_job(
    file: UploadFile = File(...),
    jobs: ToolsCustomerReportJobService = Depends(
        get_tools_customer_report_job_service
    ),
    settings: Settings = Depends(get_settings),
    template_store=Depends(get_test_report_template_resource_store),
) -> dict[str, object]:
    """Upload one source and return before slow Word automation starts."""
    root = Path(tempfile.mkdtemp(prefix="tools-customer-report-", dir=settings.data_dir))
    source = root / _safe_upload_name(file.filename, fallback="Internal Report.docx")
    output = root / _customer_report_name(source.name)
    try:
        _save_upload(file, source)
        template = resolve_customer_report_template_path(template_store)
        return jobs.start(
            root=root,
            source_path=source,
            template_path=template,
            output_path=output,
        )
    except (TestReportTemplateResourceError, ToolsError, ValueError) as exc:
        shutil.rmtree(root, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise


@router.get(
    "/customer-report/jobs/{operation_id}",
    response_model=CustomerReportJobResponse,
)
def read_customer_report_job(
    operation_id: str,
    jobs: ToolsCustomerReportJobService = Depends(
        get_tools_customer_report_job_service
    ),
) -> dict[str, object]:
    try:
        return jobs.read(operation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/customer-report/jobs/{operation_id}/download")
def download_customer_report_job(
    operation_id: str,
    jobs: ToolsCustomerReportJobService = Depends(
        get_tools_customer_report_job_service
    ),
) -> FileResponse:
    try:
        output = jobs.output_path(operation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return FileResponse(
        output,
        filename=jobs.read(operation_id).get("file_name") or output.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=BackgroundTask(jobs.complete_download, operation_id),
    )


@router.post("/customer-report")
def convert_customer_report(
    file: UploadFile = File(...),
    service: ToolsService = Depends(get_tools_service),
    settings: Settings = Depends(get_settings),
    template_store=Depends(get_test_report_template_resource_store),
) -> FileResponse:
    """Convert one uploaded compatible Internal Report without changing its source."""
    root = Path(tempfile.mkdtemp(prefix="tools-customer-report-", dir=settings.data_dir))
    source = root / _safe_upload_name(file.filename, fallback="Internal Report.docx")
    output = root / _customer_report_name(source.name)
    try:
        _save_upload(file, source)
        template = resolve_customer_report_template_path(template_store)
        result = service.generate_customer_report(
            source_path=source,
            template_path=template,
            output_path=output,
        )
    except (TestReportTemplateResourceError, ToolsError, ValueError) as exc:
        shutil.rmtree(root, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return FileResponse(
        result,
        filename=result.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=BackgroundTask(shutil.rmtree, root, ignore_errors=True),
    )


@router.post("/encrypt-copy")
def encrypt_copy(
    file: UploadFile = File(...),
    service: ToolsService = Depends(get_tools_service),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Encrypt one uploaded Office file into a new ``_Secured`` copy."""
    root = Path(tempfile.mkdtemp(prefix="tools-encrypt-copy-", dir=settings.data_dir))
    source = root / _safe_upload_name(file.filename, fallback="document.docx")
    output = root / _secured_copy_name(source.name)
    try:
        _save_upload(file, source)
        result = service.encrypt_copy(source_path=source, output_path=output)
    except (ToolsError, ValueError) as exc:
        shutil.rmtree(root, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return FileResponse(
        result,
        filename=result.name,
        media_type="application/octet-stream",
        background=BackgroundTask(shutil.rmtree, root, ignore_errors=True),
    )


@router.post("/equipment-list")
def update_equipment_list(
    file: UploadFile = File(...),
    equipment_file: UploadFile | None = File(default=None),
    references_text: str | None = Form(default=None),
    service: ToolsEquipmentReportService = Depends(get_tools_equipment_report_service),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Update a downloaded copy; uploads cannot address project or server paths."""
    report_name = Path(_safe_upload_name(file.filename, fallback="Internal Report.docx"))
    if report_name.suffix.lower() != ".docx":
        raise HTTPException(422, detail="Select the Internal Report saved as a Word Document (.docx). It must contain the Section 7 Equipment List table.")
    if equipment_file is not None:
        equipment_name = Path(_safe_upload_name(equipment_file.filename, fallback="EquipmentID.docx"))
        if equipment_name.suffix.lower() != ".docx":
            raise HTTPException(422, detail="EquipmentID must be a Word Document (.docx). Open the source in Word, use Save As > Word Document (.docx), then select it.")
    root = None
    try:
        root = Path(tempfile.mkdtemp(prefix="equipment-", dir=settings.data_dir))
        source = root / "report.docx"
        output = root / "updated.docx"
        equipment = None
        _save_upload(file, source)
        if equipment_file is not None:
            equipment = root / "EquipmentID.docx"
            _save_upload(equipment_file, equipment)
        result = service.update(source_path=source, output_path=output,
                                equipment_path=equipment, references_text=references_text)
        review = _equipment_review_header(result.statistics)
    except (LookupError, OSError, RuntimeError, ValueError) as exc:
        if root is not None:
            shutil.rmtree(root, ignore_errors=True)
        logger.warning("Standalone Equipment List update failed: %s", exc, exc_info=exc.__cause__ is not None or not isinstance(exc, ValueError))
        if isinstance(exc, ValueError):
            detail = str(exc)
        elif isinstance(exc, OSError):
            detail = "ConnLab could not write the temporary report copy. Ask your administrator to verify write access and free disk space for the local ConnLab data folder."
        else:
            detail = "ConnLab could not complete the report copy. In Settings, choose Export diagnostic package and send the ZIP for support."
        raise HTTPException(status_code=422, detail=detail) from exc
    except Exception:
        if root is not None:
            shutil.rmtree(root, ignore_errors=True)
        raise
    return FileResponse(
        result.output_path, filename=f"{report_name.stem}_EquipmentUpdated.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"X-Equipment-Review": review,
                 "Access-Control-Expose-Headers": "Content-Disposition, X-Equipment-Review"},
        background=BackgroundTask(shutil.rmtree, root, ignore_errors=True),
    )


def _equipment_review_header(statistics: dict[str, object]) -> str:
    # Keep HTTP headers bounded even for a large selection; never silently hide issues.
    review = {**statistics, "omitted": {key: 0 for key in ("unmatched", "incomplete", "expired")}}
    review.update({key: list(statistics[key]) for key in review["omitted"]})
    while True:
        encoded = json.dumps(review, ensure_ascii=True, separators=(",", ":"))
        if len(encoded) <= 7000:
            return encoded
        key = max(review["omitted"], key=lambda category: len(json.dumps(review[category])))
        review[key].pop()
        review["omitted"][key] += 1


class HeaderTextEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    text: str


_HEADER_EDITS = TypeAdapter(list[HeaderTextEdit])


@router.post("/report-header/inspect")
def inspect_report_header(
    file: UploadFile = File(...),
    service: StandaloneReportHeader = Depends(get_standalone_report_header),
    settings: Settings = Depends(get_settings),
) -> dict:
    with _header_upload(file, settings) as (_, source, _name):
        return service.inspect(source)


@router.post("/report-header/copy")
def copy_report_header(
    file: UploadFile = File(...),
    source_sha256: str = Form(...),
    edits: str = Form(...),
    service: StandaloneReportHeader = Depends(get_standalone_report_header),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    try:
        changes = [edit.model_dump() for edit in _HEADER_EDITS.validate_json(edits)]
    except ValidationError as exc:
        raise HTTPException(422, "Choose valid header edits.") from exc
    with _header_upload(file, settings, keep_until_download=True) as (root, source, name):
        target = root / "updated.docx"
        service.write_copy(source, target, source_sha256, changes)
        return FileResponse(
            target, filename=f"{name.stem}_HeaderUpdated.docx",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Access-Control-Expose-Headers": "Content-Disposition"},
            background=BackgroundTask(shutil.rmtree, root, ignore_errors=True),
        )


@contextmanager
def _header_upload(file: UploadFile, settings: Settings, *,
                   keep_until_download: bool = False) -> Iterator[tuple[Path, Path, Path]]:
    name = Path((file.filename or "").replace("\\", "/")).name
    if Path(name).suffix.casefold() != ".docx":
        raise HTTPException(422, "Select a Word Document (.docx).")
    root = None
    retain = False
    try:
        root = Path(tempfile.mkdtemp(prefix="tools-report-header-", dir=settings.data_dir))
        source = root / "report.docx"
        _save_upload(file, source)
        yield root, source, Path(name)
        retain = keep_until_download
    except ReportAuthoringConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (BadZipFile, KeyError, XMLSyntaxError) as exc:
        raise HTTPException(422, "The selected file is not a readable Word document.") from exc
    except (ValueError, OfficeProtectedDocumentError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        logger.warning("Standalone report header could not access the temporary copy", exc_info=True)
        raise HTTPException(422, "ConnLab could not access the temporary Word copy. Check local disk space and permissions.") from exc
    finally:
        if root is not None and not retain:
            shutil.rmtree(root, ignore_errors=True)


def _save_upload(file: UploadFile, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as stream:
        shutil.copyfileobj(file.file, stream)


def _safe_upload_name(name: str | None, *, fallback: str) -> str:
    candidate = Path(name or fallback).name
    candidate = re.sub(r"[^A-Za-z0-9._ -]+", "_", candidate).strip(" .")
    return candidate or fallback


def _customer_report_name(source_name: str) -> str:
    source = Path(source_name)
    stem = source.stem
    first, separator, remainder = stem.partition(" ")
    if not first.casefold().endswith("-cr"):
        first = f"{first}-CR"
    return f"{first}{separator}{remainder}{source.suffix}"


def _secured_copy_name(source_name: str) -> str:
    source = Path(source_name)
    return f"{source.stem}_Secured{source.suffix}"
