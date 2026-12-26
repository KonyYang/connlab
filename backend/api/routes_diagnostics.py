"""Local support diagnostics endpoints."""

from __future__ import annotations

import json
import logging
from threading import Lock
import os
from io import BytesIO
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.application.support_diagnostic_bundle_service import (
    SupportDiagnosticBundleService,
)


from backend.api.routes_report_preview import preview_service
from backend.application.office_diagnostics import OfficeDiagnostics
from backend.shared.logging import log_destination
from backend.infrastructure.office.compatibility_probes import WordProbes, comparison_root

_running = Lock()
router = APIRouter(prefix="/api/support", tags=["support-diagnostics"])
_logger = logging.getLogger("connlab.frontend")


class FrontendErrorReport(BaseModel):
    kind: Literal["window_error", "unhandled_rejection"]
    message: str = Field(min_length=1, max_length=2000)
    stack: str | None = Field(default=None, max_length=8000)
    page_path: str | None = Field(default=None, max_length=500)


@router.post("/frontend-errors", status_code=204)
def report_frontend_error(report: FrontendErrorReport) -> Response:
    """Record a bounded browser error without accepting arbitrary structured data."""
    _logger.error(
        "frontend_error kind=%s page=%s message=%s stack=%s",
        report.kind,
        _safe_page_path(report.page_path),
        _single_line(report.message),
        _single_line(report.stack or "unavailable"),
    )
    return Response(status_code=204)


@router.get("/diagnostics")
def export_support_diagnostics() -> StreamingResponse:
    """Download a privacy-bounded ZIP suitable for offline support."""
    logs_dir, warning = log_destination()
    manifest_value = os.getenv("CONNLAB_RELEASE_MANIFEST_PATH")
    service = SupportDiagnosticBundleService(
        logs_dir=logs_dir, logging_warning=warning,
        release_manifest_path=Path(manifest_value) if manifest_value else None,
    )
    try:
        bundle = service.build_bundle()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return StreamingResponse(
        BytesIO(bundle.content),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{bundle.filename}"',
            "Cache-Control": "no-store",
            "X-ConnLab-Diagnostics": "partial" if bundle.incomplete else "complete",
        },
    )


def _single_line(value: str) -> str:
    return " ".join(value.splitlines())


def _safe_page_path(value: str | None) -> str:
    return _single_line(value or "unknown").split("?", 1)[0]


@router.post("/diagnostics/office")
def run_office_diagnostics(
    request: Request,
    form: UploadFile | None = None, project_id: str | None = Form(None, max_length=120),
    use_alternate: bool = Form(False), x_connlab_office: Literal["run"] = Header(),
    preview=Depends(preview_service),
):
    # Never accept an arbitrary filesystem path from the browser.
    data = None
    if form is not None:
        limit = 12 * 1024 * 1024
        data = form.file.read(limit + 1)
        if not data or len(data) > limit:
            raise HTTPException(422, "Choose a non-empty DOCX up to 12 MB.")
    run = OfficeDiagnostics(WordProbes(), preview, form=data, project_id=project_id,
                            alternate=comparison_root() if use_alternate else None)

    async def progress():
        if not _running.acquire(blocking=False):
            yield b'{"status":"busy"}\n'
            return
        request.app.state.office_check = run
        iterator = run.run()
        try:
            while (row := await run_in_threadpool(next, iterator, None)) is not None:
                yield json.dumps(row).encode("utf-8") + b"\n"
        finally:
            try:
                run.cancel.set()
                iterator.close()
            finally:
                request.app.state.office_check = None
                _running.release()

    return StreamingResponse(progress(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.post("/diagnostics/office/{run_id}/cancel", status_code=204)
def cancel_office_diagnostics(request: Request, run_id: str, x_connlab_office: Literal["run"] = Header()):
    run = getattr(request.app.state, "office_check", None)
    if run is None or run.run_id != run_id:
        raise HTTPException(409, "Office check already ended.")
    run.cancel.set()
    return Response(status_code=204)
