"""Read-only preview service for specialized LLCR/CR record workbooks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
import json
from typing import Protocol

from backend.application.confirmed_matrix_llcr_cr_record_projection import (
    LlcrCrRecordDiagnostic,
    LlcrCrRecordProjection,
    build_point_profile_llcr_cr_record_projection,
    build_llcr_cr_record_projection,
)
from backend.domain import ConfirmedMatrixSnapshot
from backend.domain.llcr_record_results import CrRecordResults, LlcrRecordResults
from backend.application.matrix_test_points_authority import effective_matrix_point_profile
from backend.application.project_basic_information_output import ConfirmedBasicInformationReader
from backend.application.project_identity import select_registered_ltr


class LlcrCrRecordWorkbookPreviewNotFoundError(LookupError):
    """Raised when a project has no active confirmed Matrix authority."""


class ConfirmedMatrixAuthorityStore(Protocol):
    """Confirmed authority read capability required by specialized record preview."""

    def get_active_by_project(self, project_id: str) -> ConfirmedMatrixSnapshot | None:
        """Return the active confirmed Matrix snapshot for one project."""


class LlcrCrRecordWorkbookPreviewService:
    """Build no-write specialized record preview from confirmed contact authority."""

    def __init__(self, *, confirmed_store: ConfirmedMatrixAuthorityStore, consumer_adapter=None,
                 basic_information_reader: ConfirmedBasicInformationReader | None = None, ltr_store=None,
                 llcr_results: Callable[[str, str], LlcrRecordResults] | None = None,
                 cr_results: Callable[[str, str], CrRecordResults] | None = None) -> None:
        self._confirmed_store = confirmed_store
        self._consumer_adapter = consumer_adapter
        self._basic_information = basic_information_reader
        self._ltrs = ltr_store
        self._result_readers = {"llcr": llcr_results, "cr": cr_results}

    def preview(self, project_id: str, record_type: str = "llcr") -> LlcrCrRecordProjection:
        """Return a deterministic no-write projection for one project."""
        snapshot = self._confirmed_store.get_active_by_project(project_id)
        if snapshot is None:
            raise LlcrCrRecordWorkbookPreviewNotFoundError(
                "Active confirmed Matrix not found."
            )
        matrix_profile = effective_matrix_point_profile(snapshot)
        if matrix_profile is not None:
            projection = build_point_profile_llcr_cr_record_projection(snapshot, matrix_profile, record_type)
        else:
            effective = self._consumer_adapter.get_effective(project_id) if self._consumer_adapter else None
            projection = (build_point_profile_llcr_cr_record_projection(snapshot, effective, record_type)
                          if effective is not None else
                          _legacy_type_projection(build_llcr_cr_record_projection(snapshot), record_type))
        if self._basic_information is None and self._ltrs is None:
            return self._attach_record_results(projection)
        basic = self._basic_information.get_latest_confirmed(project_id) if self._basic_information else None
        ltr = select_registered_ltr(self._ltrs.list_by_project(project_id)) if self._ltrs else None
        metadata = {
            'ltr_number': ltr.ltr_number if ltr else projection.ltr_number,
            'tested_by': basic.values.get('project_leader', '').strip() if basic else '',
        }
        fingerprint = (sha256((projection.preview_fingerprint + json.dumps(metadata, sort_keys=True)).encode()).hexdigest()
                       if projection.preview_fingerprint else None)
        projection = replace(projection, **metadata, preview_fingerprint=fingerprint)
        return self._attach_record_results(projection)

    def _attach_record_results(self, projection: LlcrCrRecordProjection) -> LlcrCrRecordProjection:
        record_type = projection.record_type
        reader = self._result_readers.get(record_type)
        if reader is None or not projection.preview_fingerprint:
            return projection
        results = reader(projection.project_id, projection.confirmed_matrix_id)
        label = record_type.upper()
        if (results.project_id, results.matrix_id, results.matrix_revision) != (
            projection.project_id, projection.confirmed_matrix_id, projection.confirmed_revision,
        ):
            raise ValueError(f"The confirmed {label} measurement Matrix changed. Preview the record again.")
        if not results.has_content:
            return projection
        if projection.ltr_number and results.ltr_number and projection.ltr_number != results.ltr_number:
            raise ValueError(f"The confirmed {label} measurement LTR does not match the record LTR.")
        fingerprint = sha256(f"{projection.preview_fingerprint}:{results.fingerprint}".encode()).hexdigest()
        return replace(
            projection,
            preview_fingerprint=fingerprint,
            diagnostics=projection.diagnostics + _record_review_diagnostics(results, record_type),
            **{f"{record_type}_results": results},
        )


def _record_review_diagnostics(results: LlcrRecordResults, record_type: str) -> tuple[LlcrCrRecordDiagnostic, ...]:
    label = record_type.upper()
    diagnostics = [
        LlcrCrRecordDiagnostic(code=f"{record_type}_unassigned_evidence", severity="warning", message=warning)
        for warning in results.warnings
    ]
    status_messages = {"missing_data": f"Missing {label} data", "review_required": f"Review {label} measurements"}
    for step in results.steps:
        if status := status_messages.get(step.status):
            message = f"{step.group_label} · Step {step.step_token}: {status}."
            if step.message:
                message = f"{message} {step.message}"
            diagnostics.append(LlcrCrRecordDiagnostic(
                code=f"{record_type}_{step.status}", severity="warning", message=message,
                confirmed_group_id=step.group_id, confirmed_row_id=step.row_id,
            ))
    return tuple(diagnostics)


def _legacy_type_projection(
    projection: LlcrCrRecordProjection, record_type: str,
) -> LlcrCrRecordProjection:
    if record_type not in {"llcr", "cr"}:
        raise ValueError("Record type must be llcr or cr.")
    if projection.status in {"blocked", "review_required"}:
        return replace(
            projection,
            record_type=record_type,
            delta_r_enabled=record_type == "llcr",
        )
    expected = "llcr" if record_type == "llcr" else "cr_specified_current"
    sections = tuple(
        replace(section, record_type=record_type)
        for section in projection.sections
        if section.record_type == expected
    )
    status = projection.status if sections else "empty"
    fingerprint = (
        sha256(f"{projection.preview_fingerprint}:{record_type}".encode("utf-8")).hexdigest()
        if status == "ready" and projection.preview_fingerprint
        else None
    )
    return replace(
        projection,
        status=status,
        sections=sections if status == "ready" else (),
        preview_fingerprint=fingerprint,
        record_type=record_type,
        delta_r_enabled=record_type == "llcr",
    )
