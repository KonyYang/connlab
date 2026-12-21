"""Independent temperature-data tools; no project identity or filesystem paths in inputs."""

from datetime import datetime
import json
import logging
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from backend.api.dependencies import get_tools_temperature_service
from backend.api.temperature_schemas import (
    CurrentRequest, DeratingRequest, DownloadTemperatureRequest, PreparationRequest,
)
from backend.application.temperature_data_preparation import prepare_data
from backend.application.tools_temperature_service import DeratingParameters, ToolsTemperatureService
from backend.application.report_tools_package import MAX_SOURCE, ReportToolsPackage
from backend.domain.temperature_rise import calculate_current, generate_derating
from backend.infrastructure.files.temperature_results_download import save_to_downloads

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/api/tools/temperature-rise', tags=['tools'])


def _call(operation):
    try:
        return operation()
    except (ValueError, OverflowError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else 'The entered values are too large. Check readings, units and coefficients.'
        raise HTTPException(status_code=422, detail=message) from exc


@router.post('/import')
def import_temperature_workbook(file: UploadFile = File(...), sheet_name: str | None = Form(None),
                                header_row: int | None = Form(None, ge=1, le=20000),
                                start_row: int | None = Form(None, ge=2, le=20000),
                                end_row: int | None = Form(None, ge=2, le=20000),
                                service: ToolsTemperatureService = Depends(get_tools_temperature_service)):
    content = file.file.read(25 * 1024 * 1024 + 1)
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=422, detail='Select a workbook smaller than 25 MB.')
    rows = (header_row, start_row, end_row)
    if any(row is not None for row in rows) and any(row is None for row in rows):
        raise HTTPException(status_code=422, detail='Set all three rows to correct the data region.')
    region = rows if all(row is not None for row in rows) else None
    result = _call(lambda: service.import_workbook(content, file.filename or 'Scanner.xlsx', sheet_name, region=region))
    response = jsonable_encoder(result)
    if result.selection is not None:
        # Domain metadata is immutable pairs; the HTTP contract is a source-indexed object.
        response['selection']['channel_names'] = dict(result.selection.channel_names)
    return response


@router.post('/prepare')
def prepare_temperature_data(request: PreparationRequest):
    return _call(lambda: prepare_data(request.table.domain(), request.selection.domain(),
                                     acknowledge_warnings=request.acknowledge_warnings))


@router.post('/analyze')
def analyze_temperature_data(request: PreparationRequest,
                             service: ToolsTemperatureService = Depends(get_tools_temperature_service)):
    return _call(lambda: service.analyze(request.table.domain(), request.selection.domain(),
        acknowledge_warnings=request.acknowledge_warnings, zero_intercept=request.zero_intercept))


@router.post('/current')
def calculate_temperature_current(request: CurrentRequest):
    return {'current': _call(lambda: calculate_current(request.coefficients.domain(), request.target_rise))}


@router.post('/derating')
def generate_temperature_derating(request: DeratingRequest):
    return _call(lambda: generate_derating(request.coefficients.domain(), max_temperature=request.max_temperature,
                                          step=request.step, ambient_point=request.ambient_point))


@router.post('/download')
def download_temperature_workbook(request: DownloadTemperatureRequest,
                                  service: ToolsTemperatureService = Depends(get_tools_temperature_service)):
    name, content = _call(lambda: service.download(request.table.domain(), request.selection.domain(),
        acknowledge_warnings=request.acknowledge_warnings, zero_intercept=request.zero_intercept,
        maximum_coefficients=request.maximum_coefficients.domain() if request.maximum_coefficients else None,
        average_coefficients=request.average_coefficients.domain() if request.average_coefficients else None,
        target_rise=request.target_rise,
        derating_parameters=DeratingParameters(**request.derating.model_dump()) if request.derating else None,
        report_metadata=request.report_metadata.application()))
    return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}"})


def _report_package(service):
    return ReportToolsPackage(service, None,
        temperature_request_validator=lambda value: DownloadTemperatureRequest.model_validate(value).model_dump())


@router.post('/export-folder')
def export_temperature_results_folder(file: UploadFile = File(...), request: str = Form(..., max_length=8 * 1024 * 1024),
                                      service: ToolsTemperatureService = Depends(get_tools_temperature_service)):
    original = file.file.read(MAX_SOURCE + 1)
    def export():
        return _report_package(service).temperature_folder(original, file.filename or 'Scanner.xlsx', json.loads(request))
    folder_name, files = _call(export)
    settings = files['manifest.json']
    manifest = json.loads(settings)
    parts = (
        ('folder_name', None, folder_name.encode('utf-8')),
        ('manifest', 'manifest.json', settings),
        ('source', 'source.bin', files[manifest['sources'][0]['entry']]),
        ('summary', 'results.xlsx', files[manifest['summary']['entry']]),
    )
    boundary = uuid4().hex
    def body():
        for field, name, content in parts:
            disposition = f'Content-Disposition: form-data; name="{field}"'
            if name is not None:
                disposition += f'; filename="{name}"\r\nContent-Type: application/octet-stream'
            yield f'--{boundary}\r\n{disposition}\r\n\r\n'.encode('ascii')
            yield content
            yield b'\r\n'
        yield f'--{boundary}--\r\n'.encode('ascii')
    return StreamingResponse(body(), media_type=f'multipart/form-data; boundary={boundary}',
                             headers={'Cache-Control': 'no-store'})


@router.post('/save-results', status_code=201)
def save_temperature_results(http: Request, file: UploadFile = File(...), request: str = Form(...),
                             service: ToolsTemperatureService = Depends(get_tools_temperature_service)):
    loopback = {'localhost', '127.0.0.1', '::1'}
    if (http.url.hostname not in loopback or not http.client or http.client.host not in loopback
            or http.headers.get('origin') != f'{http.url.scheme}://{http.url.netloc}'
            or http.headers.get('x-connlab-local-temperature-save') != '1'):
        raise HTTPException(403, 'Save temperature results from ConnLab on this computer.')

    original = file.file.read(MAX_SOURCE + 1)
    folder_name, files = _call(lambda: _report_package(service).temperature_folder(
        original, file.filename or 'Scanner.xlsx', json.loads(request), saved_at=datetime.now()))
    try:
        saved = save_to_downloads(folder_name, files)
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning('Could not save temperature results to Downloads', exc_info=True)
        raise HTTPException(422, 'Could not save temperature results. Check that your Downloads folder is available and writable, then retry.') from exc
    return {'folder_name': saved.name, 'folder_path': str(saved)}


@router.post('/export-package')
def export_temperature_report_package(file: UploadFile = File(...), request: str = Form(..., max_length=8 * 1024 * 1024),
                                      service: ToolsTemperatureService = Depends(get_tools_temperature_service)):
    content = file.file.read(25 * 1024 * 1024 + 1)
    def export():
        selected = DownloadTemperatureRequest.model_validate_json(request).model_dump()
        return _report_package(service).export_temperature(content, file.filename or 'Scanner.xlsx', selected)
    name, packed = _call(export)
    return Response(packed, media_type='application/zip',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}"})
