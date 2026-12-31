"""Report Workspace preparation and copy downloads, never an official publish route."""
from dataclasses import asdict
import logging
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from backend.api.dependencies import (
    get_report_authoring_service, get_session, get_worksheet_matrices, get_worksheet_reader,
)
from backend.infrastructure.storage.repositories.intake import ApplicationFormRepository
from backend.application.report_authoring.results_worksheet import worksheet_plan, worksheet_word
from backend.application.report_tools_package import MAX_MANIFEST, MAX_SOURCE, MAX_SUMMARY
from backend.api.routes_report_candidates import router as candidates_router
from backend.api.routes_live_report import router as live_router
from backend.api.routes_internal_report import router as internal_router
from backend.api.routes_report_preview import router as preview_router
from backend.api.routes_measurement_import import router as measurement_router
from backend.api.routes_worksheet_drafts import router as worksheet_drafts_router
from backend.api.report_authoring_schemas import ProjectInformationPreview, ProjectInformationApply
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.report_authoring_schemas import MappingRequest, SelectBaseRequest, ResultImportRequest, FactUpdateRequest, ResultUpdateRequest
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.api.report_authoring_schemas import PhotoUpdateRequest
from backend.api.report_authoring_schemas import CustomerCopyRequest, CustomerCheckRequest
from backend.api.report_authoring_schemas import AdoptWorkingCopyRequest, WorkingLlcrRequest
from backend.api.report_authoring_schemas import InventoryRetainRequest, AssemblyPreviewRequest, AssemblyApplyRequest
from backend.api.report_authoring_schemas import DocumentReviewRequest, PhotoPlanRequest, RegionReviewRequest, VisualPageReviewRequest
from backend.api.report_authoring_schemas import DeliveryPreviewRequest, DeliverySaveRequest, DeliveryResumeRequest, DeliveryContentReviewRequest
from backend.api.report_authoring_schemas import ConsistencyReviewRequest
from backend.application.report_authoring import consistency


router = APIRouter(prefix="/api/projects/{project_id}/report-workspace/authoring")
router.include_router(candidates_router)
router.include_router(internal_router)
router.include_router(live_router)
router.include_router(preview_router)
router.include_router(worksheet_drafts_router)
router.include_router(measurement_router)
logger = logging.getLogger(__name__)
from backend.api.report_force_schemas import ForceSource, ForceConfirm, ForceWrite, ForceKeep
from backend.application.report_authoring.force_adoption import write_selected, keep_word


def _delivery_preview(service, project_id, request=None):
    result = service.delivery.preview(project_id, request) if request else service.delivery.status(project_id)
    return {key: value for key, value in result.items() if not key.startswith('_')}


@router.get('/delivery')
def delivery_status(project_id: str, service=Depends(get_report_authoring_service)):
    try:
        return _delivery_preview(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/delivery/preview')
def delivery_preview(project_id: str, request: DeliveryPreviewRequest, service=Depends(get_report_authoring_service)):
    try:
        return _delivery_preview(service, project_id, request.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/delivery/consistency-review', dependencies=[Depends(require_project_folder_write_slot)])
def review_consistency(project_id: str, request: ConsistencyReviewRequest, service=Depends(get_report_authoring_service)):
    try:
        consistency.confirm(service.delivery, project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/delivery/content-review', dependencies=[Depends(require_project_folder_write_slot)])
def delivery_content_review(project_id: str, request: DeliveryContentReviewRequest, service=Depends(get_report_authoring_service)):
    try:
        service.delivery.confirm_content(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/delivery/save', dependencies=[Depends(require_project_folder_write_slot)])
def delivery_save(project_id: str, request: DeliverySaveRequest, service=Depends(get_report_authoring_service)):
    try:
        service.delivery.save(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/delivery/resume', dependencies=[Depends(require_project_folder_write_slot)])
def delivery_resume(project_id: str, request: DeliveryResumeRequest, service=Depends(get_report_authoring_service)):
    try:
        service.delivery.save(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


def _state(service, project_id):
    state, context = service.state(project_id)
    payload = asdict(state)
    from backend.application.report_authoring.photo_evidence import project_photo_steps
    project_photo_steps(service, project_id, context.get('matrix_id'), payload['mappings'])
    if service.live and state.live is not None:
        payload['live'] = service.live.describe(state, context=context)
    payload["context"] = context
    payload['delivery'] = service.delivery.public_projection(state.delivery)
    payload['applied_result_ids'] = service.active_result_ids(state)
    for source in payload["sources"]:
        source["download_url"] = f"/api/projects/{quote(project_id, safe='')}/report-workspace/authoring/sources/{source['source_id']}/download"
    for output in (*payload["outputs"], *payload["customer_outputs"]):
        output["file_name"] = output["artifact"]["file_name"]
        output["download_url"] = f"/api/projects/{quote(project_id, safe='')}/report-workspace/authoring/outputs/{output['output_id']}/download"
    return payload


def _error(exc):
    if isinstance(exc, CurrentReportFileConflictError):
        return HTTPException(409, str(exc))
    if isinstance(exc, LookupError):
        return HTTPException(404, "Report evidence is not available in this project.")
    if isinstance(exc, ReportAuthoringConflict):
        return HTTPException(409, str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(422, str(exc))
    logger.exception("Report evidence storage failed")
    return HTTPException(503, "Report evidence cannot be read or saved. Check storage access and retry.")


@router.get('/outputs/{output_id}/document-review')
def document_review(project_id: str, output_id: str, expected_revision: int, service=Depends(get_report_authoring_service)):
    try:
        return service.document_review.inspect(project_id, output_id, expected_revision)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/photos/plan', dependencies=[Depends(require_project_folder_write_slot)])
def photo_plan(project_id: str, request: PhotoPlanRequest, service=Depends(get_report_authoring_service)):
    try:
        service.photo_plan.confirm(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/document-review/regions', dependencies=[Depends(require_project_folder_write_slot)])
def confirm_regions(project_id: str, request: RegionReviewRequest, service=Depends(get_report_authoring_service)):
    try:
        service.document_review.confirm_regions(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


# Sync endpoints are dispatched by FastAPI to its thread pool. Word never blocks
# the async event loop, and the rendering adapter has its own bounded worker.
@router.post('/visual-preview', dependencies=[Depends(require_project_folder_write_slot)])
def visual_preview(project_id: str, request: DocumentReviewRequest, service=Depends(get_report_authoring_service)):
    try:
        service.document_review.render(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/outputs/{output_id}/visual-preview')
def download_visual_preview(project_id: str, output_id: str, service=Depends(get_report_authoring_service)):
    try:
        content, name = service.document_review.preview_content(project_id, output_id)
        return Response(content, media_type='application/pdf', headers={
            'Content-Disposition': f"inline; filename*=UTF-8''{quote(name, safe='')}",
            'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-cache'})
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/visual-preview/review', dependencies=[Depends(require_project_folder_write_slot)])
def review_visual_pages(project_id: str, request: VisualPageReviewRequest, service=Depends(get_report_authoring_service)):
    try:
        service.document_review.review_pages(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get("")
def state(project_id: str, service=Depends(get_report_authoring_service)):
    try:
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/outputs/{output_id}/fact-targets')
def fact_targets(project_id: str, output_id: str, expected_revision: int, old_text: str,
                 service=Depends(get_report_authoring_service)):
    try:
        return service.fact_targets(project_id, output_id, expected_revision, old_text)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/sources/{source_id}/region')
def source_region(project_id: str, source_id: str, service=Depends(get_report_authoring_service)):
    try:
        return service.source_region(project_id, source_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/sources", dependencies=[Depends(require_project_folder_write_slot)])
def upload_source(project_id: str, role: str = Form(...), expected_revision: int = Form(ge=0),
                        file: UploadFile = File(...), service=Depends(get_report_authoring_service)):
    limit = 220 if role == 'tools_result_package' else 50
    content = file.file.read(limit * 1024 * 1024 + 1)
    if len(content) > limit * 1024 * 1024:
        raise HTTPException(413, f"Report evidence exceeds the {limit} MB limit.")
    try:
        service.add_source(project_id, role=role, file_name=file.filename or "", content=content, expected_revision=expected_revision)
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/reference-review")
def review_reference(project_id: str, expected_revision: int = Form(ge=0),
                     file: UploadFile = File(...), service=Depends(get_report_authoring_service)):
    content = file.file.read(50 * 1024 * 1024 + 1)
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(413, "Select a historical report of up to 50 MB.")
    try:
        source = service.review_reference(project_id, file_name=file.filename or "", content=content,
                                          expected_revision=expected_revision)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc
    return {"source_id": source.source_id, "revision": expected_revision}


@router.delete("/reference-review/{source_id}")
def cancel_reference_review(project_id: str, source_id: str, service=Depends(get_report_authoring_service)):
    service.assets.forget_reference_review(project_id, source_id)
    return {"cancelled": True}


@router.post('/sources/temperature-results-folder', dependencies=[Depends(require_project_folder_write_slot)])
def upload_temperature_results_folder(project_id: str, expected_revision: int = Form(ge=0),
                                      manifest: UploadFile = File(...), source: UploadFile = File(...),
                                      summary: UploadFile = File(...), service=Depends(get_report_authoring_service)):
    def read(file, limit):
        content = file.file.read(limit + 1)
        if len(content) > limit:
            raise HTTPException(413, 'A temperature result file exceeds its size limit.')
        return content
    try:
        service.add_temperature_results_folder(project_id, manifest=read(manifest, MAX_MANIFEST),
            source_name=source.filename or '', source=read(source, MAX_SOURCE),
            summary_name=summary.filename or '', summary=read(summary, MAX_SUMMARY),
            expected_revision=expected_revision)
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/worksheet')
def get_worksheet(project_id: str, response: Response, matrices=Depends(get_worksheet_matrices),
                  session=Depends(get_session)):
    response.headers['Cache-Control'] = 'no-store'

    def read_transfer():
        forms = ApplicationFormRepository(session).list_by_project(project_id)
        if len(forms) == 1:
            return forms[0].transfer_time_hint or ""
        return ""


    try:
        return worksheet_plan(matrices, project_id, read_transfer=read_transfer)
    except (LookupError, ValueError) as exc:
        raise _error(exc) from exc


@router.get('/worksheet/word')
def get_worksheet_word(project_id: str, matrix_id: str, response: Response, service=Depends(get_report_authoring_service),
                       reader=Depends(get_worksheet_reader)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return worksheet_word(service, reader, project_id, matrix_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get("/coverage")
def coverage(project_id: str, service=Depends(get_report_authoring_service)):
    try:
        return service.coverage(project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/inventory')
def inventory(project_id: str, service=Depends(get_report_authoring_service)):
    try:
        return service.inventory.scan(project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/inventory/retain', dependencies=[Depends(require_project_folder_write_slot)])
def retain_inventory(project_id: str, request: InventoryRetainRequest, service=Depends(get_report_authoring_service)):
    try:
        service.retain_inventory(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/assembly/preview', dependencies=[Depends(require_project_folder_write_slot)])
def preview_assembly(project_id: str, request: AssemblyPreviewRequest, service=Depends(get_report_authoring_service)):
    try:
        service.assembly.preview(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/assembly/apply', dependencies=[Depends(require_project_folder_write_slot)])
def apply_assembly(project_id: str, request: AssemblyApplyRequest, service=Depends(get_report_authoring_service)):
    try:
        service.assembly.apply(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/mappings", dependencies=[Depends(require_project_folder_write_slot)])
def save_mapping(project_id: str, request: MappingRequest, service=Depends(get_report_authoring_service)):
    try:
        values = request.model_dump()
        values["sample_ids"] = tuple(values["sample_ids"])
        service.save_mapping(project_id, **values)
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get("/sources/{source_id}/download")
def download_source(project_id: str, source_id: str, service=Depends(get_report_authoring_service)):
    try:
        source, content = service.source_content(project_id, source_id)
        return Response(content, media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(source.file_name, safe='')}",
            "X-Content-Type-Options": "nosniff"})
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


class TableFormatApply(DocumentReviewRequest):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def get_table_format_repair(service=Depends(get_report_authoring_service)):
    from backend.application.report_authoring.table_format import TableFormatRepair
    from backend.infrastructure.office.report_authoring.table_format import repair_table_format

    return TableFormatRepair(service, repair_table_format)


@router.post('/table-format/preview')
def preview_table_format(project_id: str, request: DocumentReviewRequest,
                         repair=Depends(get_table_format_repair)):
    try:
        return repair.preview(project_id, request)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/table-format/apply', dependencies=[Depends(require_project_folder_write_slot)])
def apply_table_format(project_id: str, request: TableFormatApply,
                       repair=Depends(get_table_format_repair)):
    try:
        repair.apply(project_id, request)
        return _state(repair.service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


def get_working_report_preparation(authoring=Depends(get_report_authoring_service)):
    from backend.application.report_authoring.project_information import WorkingReportPreparation
    from backend.infrastructure.office.report_authoring.project_word import prepare_word

    return WorkingReportPreparation(authoring, prepare_word)


@router.get('/project-information')
def project_information(project_id: str, preparation=Depends(get_working_report_preparation)):
    try:
        summary = preparation.summary(project_id)
        checksum = summary.pop('template_sha256')
        base = f"/api/projects/{quote(project_id, safe='')}/report-workspace/authoring/project-information"
        return {**summary, 'template_url': f'{base}/template/{checksum}' if checksum else None}
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/project-information/template/{checksum}')
def download_approved_template(project_id: str, checksum: str, preparation=Depends(get_working_report_preparation)):
    try:
        source, content = preparation.template_copy(project_id, checksum)
        return Response(content, media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(source.file_name, safe='')}",
                                 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/project-information/template/{checksum}')
def open_approved_template(project_id: str, checksum: str, preparation=Depends(get_working_report_preparation)):
    try:
        source, content = preparation.template_copy(project_id, checksum)
        preparation.authoring.assets.open_preview(project_id, source, content)
        return {'status': 'opened'}
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/project-information/preview')
def preview_project_information(project_id: str, request: ProjectInformationPreview,
                                preparation=Depends(get_working_report_preparation)):
    try:
        return preparation.preview(project_id, request)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/project-information/apply', dependencies=[Depends(require_project_folder_write_slot)])
def apply_project_information(project_id: str, request: ProjectInformationApply,
                              preparation=Depends(get_working_report_preparation)):
    try:
        preparation.apply(project_id, request)
        return _state(preparation.authoring, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/base", dependencies=[Depends(require_project_folder_write_slot)])
def select_base(project_id: str, request: SelectBaseRequest, service=Depends(get_report_authoring_service)):
    try:
        service.select_base(project_id, request.source_id, request.expected_revision, confirm_replace=request.confirm_replace)
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get("/outputs/{output_id}/download")
def download_output(project_id: str, output_id: str, service=Depends(get_report_authoring_service)):
    try:
        artifact, content = service.output_content(project_id, output_id)
        return Response(content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(artifact.file_name, safe='')}",
                     "X-Content-Type-Options": "nosniff"})
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/outputs/{output_id}/open')
def open_output(project_id: str, output_id: str, service=Depends(get_report_authoring_service)):
    try:
        service.open_output(project_id, output_id)
        return {'status': 'opened'}
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/working-copy/adopt', dependencies=[Depends(require_project_folder_write_slot)])
def adopt_working_copy(project_id: str, request: AdoptWorkingCopyRequest, service=Depends(get_report_authoring_service)):
    try:
        service.adopt_current(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/working-copy/llcr', dependencies=[Depends(require_project_folder_write_slot)])
def update_working_llcr(project_id: str, request: WorkingLlcrRequest, service=Depends(get_report_authoring_service)):
    try:
        service.update_llcr_copy(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


def _equipment_docx_content(file: UploadFile) -> bytes:
    content = file.file.read(20 * 1024 * 1024 + 1)
    if not file.filename or not file.filename.lower().endswith('.docx') or len(content) > 20 * 1024 * 1024:
        raise HTTPException(422, 'Choose an EquipmentID DOCX smaller than 20 MB.')
    return content


class EquipmentReviewRequest(BaseModel, extra='forbid'):
    expected_revision: int = Field(ge=0)
    report_ids: list[str] | None = Field(max_length=1000)
    dates_tested: str = Field(default='', max_length=20000)


@router.post('/working-copy/equipment/review')
def review_working_equipment(project_id: str, request: EquipmentReviewRequest,
                             service=Depends(get_report_authoring_service)):
    from backend.application.report_authoring import equipment_review
    try:
        # Only legacy callers omitting this field should use the dates saved in Word.
        dates = request.dates_tested if 'dates_tested' in request.model_fields_set else None
        return equipment_review.review(service, project_id, request.expected_revision, request.report_ids,
                                       dates_tested=dates)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/working-copy/equipment')
def working_equipment_seed(project_id: str, expected_revision: int, review: bool = False, service=Depends(get_report_authoring_service)):
    try:
        if review:
            from backend.application.report_authoring import equipment_review
            return equipment_review.review(service, project_id, expected_revision)
        return {'ids': service.equipment_seed(project_id, expected_revision)}
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/working-copy/equipment', dependencies=[Depends(require_project_folder_write_slot)])
def update_working_equipment(project_id: str, expected_revision: int = Form(ge=0),
    expected_sha256: str = Form(pattern=r'^[0-9a-f]{64}$'), references_text: str | None = Form(default=None, max_length=20000),
    report_ids: str | None = Form(default=None, max_length=20000),
    catalog_sha256: str | None = Form(default=None, pattern=r'^[0-9a-f]{64}$'),
    replace_reviewed: bool = Form(default=False),
    file: UploadFile | None = File(default=None), service=Depends(get_report_authoring_service)):
    content = _equipment_docx_content(file) if file else None
    try:
        state = service.update_equipment_copy(project_id, {'expected_revision': expected_revision,
            'expected_sha256': expected_sha256, 'catalog_sha256': catalog_sha256, 'replace_reviewed': replace_reviewed},
            content=content, references_text=references_text, report_ids=report_ids)
        return _state(service, project_id) if state is not None else {'status': 'source_required', 'project_id': project_id}
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/working-copy/equipment/inspect')
def inspect_working_equipment(project_id: str, file: UploadFile = File(), service=Depends(get_report_authoring_service)):
    content = _equipment_docx_content(file)
    try:
        return {'ids': service.inspect_equipment_ids(project_id, content)}
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get("/sources/{source_id}/table")
def source_table(project_id: str, source_id: str, sheet_name: str = "", service=Depends(get_report_authoring_service)):
    try:
        return asdict(service.source_table(project_id, source_id, sheet_name))
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/sources/{source_id}/package')
def source_package(project_id: str, source_id: str, service=Depends(get_report_authoring_service)):
    try:
        return service.source_package(project_id, source_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/results/preview")
def preview_result(project_id: str, request: ResultImportRequest, service=Depends(get_report_authoring_service)):
    try:
        return service.preview_result(project_id, request.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/results/confirm", dependencies=[Depends(require_project_folder_write_slot)])
def confirm_result(project_id: str, request: ResultImportRequest, service=Depends(get_report_authoring_service)):
    try:
        service.confirm_result(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/facts/preview")
def preview_facts(project_id: str, request: FactUpdateRequest, service=Depends(get_report_authoring_service)):
    try:
        return service.preview_facts(project_id, request.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post("/facts/apply", dependencies=[Depends(require_project_folder_write_slot)])
def apply_facts(project_id: str, request: FactUpdateRequest, service=Depends(get_report_authoring_service)):
    try:
        service.apply_facts(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/outputs/{output_id}/result-targets/{result_id}')
def result_targets(project_id: str, output_id: str, result_id: str, expected_revision: int,
                   service=Depends(get_report_authoring_service)):
    try:
        return service.result_targets(project_id, output_id, result_id, expected_revision)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/results/apply', dependencies=[Depends(require_project_folder_write_slot)])
def apply_result(project_id: str, request: ResultUpdateRequest, service=Depends(get_report_authoring_service)):
    try:
        service.apply_result(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/outputs/{output_id}/photos')
def photo_slots(project_id: str, output_id: str, expected_revision: int, service=Depends(get_report_authoring_service)):
    try:
        return service.photo_slots(project_id, output_id, expected_revision)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/outputs/{output_id}/photos/{slot_id}')
def photo_content(project_id: str, output_id: str, slot_id: str, thumbnail: bool = False,
                  service=Depends(get_report_authoring_service)):
    try:
        content, mime = service.photo_content(project_id, output_id, slot_id, thumbnail=thumbnail)
        return Response(content, media_type=mime, headers={'X-Content-Type-Options': 'nosniff'})
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/photos/apply', dependencies=[Depends(require_project_folder_write_slot)])
def apply_photos(project_id: str, request: PhotoUpdateRequest, service=Depends(get_report_authoring_service)):
    try:
        service.apply_photos(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/customer/inspect')
def inspect_customer(project_id: str, request: CustomerCopyRequest, service=Depends(get_report_authoring_service)):
    try:
        return service.inspect_customer(project_id, request.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/customer/generate', dependencies=[Depends(require_project_folder_write_slot)])
def generate_customer(project_id: str, request: CustomerCopyRequest, service=Depends(get_report_authoring_service)):
    try:
        service.generate_customer(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/customer/check', dependencies=[Depends(require_project_folder_write_slot)])
def check_customer(project_id: str, request: CustomerCheckRequest, service=Depends(get_report_authoring_service)):
    try:
        service.customer_check(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.get('/customer/{output_id}/part')
def customer_part(project_id: str, output_id: str, part: str, service=Depends(get_report_authoring_service)):
    try:
        content = service.customer_part(project_id, output_id, part)
        return Response(content, media_type='application/octet-stream', headers={
            'Content-Disposition': f"attachment; filename*=UTF-8''{quote(part.rsplit('/', 1)[-1], safe='')}",
            'X-Content-Type-Options': 'nosniff'})
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc

@router.post('/force-workbook/preview')
def preview_force_workbook(project_id: str, request: ForceSource, service=Depends(get_report_authoring_service)):
    try:
        return service.force_workbook.preview(project_id, request.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/force-workbook/confirm', dependencies=[Depends(require_project_folder_write_slot)])
def confirm_force_workbook(project_id: str, request: ForceConfirm, service=Depends(get_report_authoring_service)):
    try:
        service.force_workbook.confirm(project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/force-workbook/write', dependencies=[Depends(require_project_folder_write_slot)])
def write_force_workbook(project_id: str, request: ForceWrite, service=Depends(get_report_authoring_service)):
    try:
        write_selected(service, project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/word-reconciliation/keep', dependencies=[Depends(require_project_folder_write_slot)])
@router.post('/force-workbook/keep-word', dependencies=[Depends(require_project_folder_write_slot)])
def keep_force_word_text(project_id: str, request: ForceKeep, service=Depends(get_report_authoring_service)):
    try:
        keep_word(service, project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc

@router.post('/word-reconciliation/restore-verdict', dependencies=[Depends(require_project_folder_write_slot)])
def restore_word_verdict(project_id: str, request: ForceKeep, service=Depends(get_report_authoring_service)):
    from backend.application.report_authoring.word_verdicts import restore
    try:
        restore(service, project_id, request.model_dump())
        return _state(service, project_id)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc
