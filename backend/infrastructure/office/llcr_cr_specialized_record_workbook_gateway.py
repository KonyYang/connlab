"""Macro-free openpyxl workbook writer for LLCR/CR specialized records."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import mkstemp
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from backend.application.confirmed_matrix_llcr_cr_record_projection import (
    LlcrCrRecordProjection,
)
from backend.domain.llcr_record_results import LlcrRecordResults
from backend.infrastructure.office.llcr_cr_record_workbook_layout import (
    confirmed_resistance_grid,
    set_column_widths,
    write_header_row,
    write_macro_style_contact_resistance_category_sheet,
    write_macro_style_contact_resistance_summary,
)


class LlcrCrSpecializedRecordWorkbookGateway:
    """Write one fresh macro-free `.xlsx` workbook from a ready projection."""

    def write(self, *, output_path: Path, projection: LlcrCrRecordProjection) -> Path:
        """Create the fixed workbook layout without mutating source authority."""
        target = Path(output_path)
        if target.suffix.lower() != ".xlsx":
            raise ValueError("LLCR/CR specialized record output must be .xlsx.")
        if projection.status not in {"ready", "complete", "partial_compatible"}:
            raise ValueError("A ready LLCR/CR record preview is required for generation.")
        if projection.record_type not in {"llcr", "cr"}:
            raise ValueError("A single LLCR or CR record type is required for generation.")
        if not target.parent.is_dir():
            raise FileNotFoundError(f"Output directory does not exist: {target.parent}")

        workbook = Workbook()
        workbook.remove(workbook.active)
        self._write_macro_style_workbook(workbook, projection)
        warning_ranges = _number_stored_as_text_warning_ranges(workbook)
        workbook.save(target)
        _suppress_number_stored_as_text_warnings(target, warning_ranges)
        return target

    def _write_macro_style_workbook(
        self,
        workbook: Workbook,
        projection: LlcrCrRecordProjection,
    ) -> None:
        summary = workbook.create_sheet("Summary")
        grouped: dict[str, list] = {}
        for section in projection.sections:
            if section.record_type != projection.record_type:
                raise ValueError("Record projection mixes LLCR and CR sections.")
            key = section.category_id or section.record_prefix or section.category_label or "Points"
            grouped.setdefault(key, []).append(section)
        record_type = projection.record_type
        results = projection.llcr_results if record_type == "llcr" else projection.cr_results
        confirmed_readings = (
            confirmed_resistance_grid(projection.sections, results, record_type=record_type) if results else {}
        )
        evidence_name = f"{record_type.upper()} Evidence"
        used_names = {"Summary", evidence_name} if results else {"Summary"}
        category_outputs = []
        for sections in grouped.values():
            sheet_name = _sheet_name(
                sections[0].record_prefix or sections[0].category_label or "Points",
                used_names,
            )
            used_names.add(sheet_name)
            sheet = workbook.create_sheet(sheet_name)
            stats_cells = write_macro_style_contact_resistance_category_sheet(
                sheet,
                sections,
                record_type=projection.record_type,
                delta_r_enabled=projection.delta_r_enabled,
                ltr_number=projection.ltr_number,
                tested_by=projection.tested_by,
                confirmed_readings=confirmed_readings,
            )
            category_outputs.append((
                sheet_name,
                tuple(sections),
                stats_cells,
                sections[0].category_label or sections[0].record_prefix or "Statistics",
            ))
        write_macro_style_contact_resistance_summary(
            summary,
            category_outputs,
            parameter_labels=projection.summary_parameter_labels,
            record_type=projection.record_type,
        )

        if results:
            _write_record_evidence(
                workbook.create_sheet(evidence_name),
                results,
                {slot[:3] for slot in confirmed_readings},
                record_type=record_type,
            )


_STATUS_LABELS = {
    "not_measured": "Not measured",
    "missing_data": "Missing data",
    "review_required": "Review required",
    "pass": "Pass",
    "fail": "Fail",
}
_EVIDENCE_READING_HEADERS = (
    "Group", "Step", "Step status", "Numbered grid", "Record", "Execution", "Stage",
    "Result", "Confirmed by", "Confirmed at", "Review basis",
    "Sample", "Category", "Point", "Quantity", "Confirmed value", "Unit",
    "Raw reading", "Source unit", "Corrected (mΩ)",
)
_CR_EVIDENCE_HEADERS = (
    "Specified current (A)", "Measured current (A)", "Source specified current (A)",
    "Bulk voltage (source unit)", "Calculation",
)
_EVIDENCE_AUDIT_HEADERS = (
    "Criterion", "Reading result", "Source file", "Source sheet", "Source cells", "Source SHA-256",
    "Review ID", "Review version", "Request ID", "Source ID", "Baseline review ID", "Completion ID",
)


def _write_record_evidence(
    sheet, results: LlcrRecordResults, mapped_steps: set[tuple[str, str, str]], *, record_type: str,
) -> None:
    is_cr = record_type == "cr"
    detail_headers = _CR_EVIDENCE_HEADERS if is_cr else ("Baseline (mΩ)",)
    headers = (*_EVIDENCE_READING_HEADERS, *detail_headers, *_EVIDENCE_AUDIT_HEADERS)
    for label, value in (
        ("LTR", results.ltr_number),
        ("Confirmed Matrix", results.matrix_id),
        ("Matrix revision", results.matrix_revision),
        ("Evidence snapshot", results.fingerprint),
    ):
        _append_evidence_text(sheet, (label, value))
        sheet.cell(sheet.max_row, 1).font = Font(bold=True)
    for warning in results.warnings:
        _append_evidence_text(sheet, ("Review note", warning))
    header_row = sheet.max_row + 2
    write_header_row(sheet, header_row, headers)
    for step in results.steps:
        key = step.key
        grid = ""
        if step.current is not None:
            grid = "Filled" if key in mapped_steps else "Review sample/point slots"
        step_fields = (step.group_label, step.step_token, _STATUS_LABELS[step.status], grid)
        if step.current is None and not step.history:
            _append_evidence_text(sheet, (*step_fields, "", "", "", "", "", "", step.message))
            continue
        for run in (*step.history, *((step.current,) if step.current else ())):
            is_current = run is step.current
            run_fields = (
                "Current" if is_current else "Historical",
                "Retest" if run.completion_id else "First execution",
                run.stage,
                _STATUS_LABELS.get(run.verdict, run.verdict),
                run.confirmed_by, run.confirmed_at, run.reason or step.message,
            )
            for reading in run.readings:
                detail_fields = (
                    (reading.specified_current_a, reading.actual_current_a, reading.source_specified_current_a,
                     reading.bulk_voltage, reading.calculation)
                    if is_cr else (reading.baseline_value,)
                )
                reading_fields = (
                    reading.sample_id, reading.category, reading.point_id, run.quantity,
                    reading.value, reading.unit, reading.raw_value, reading.source_unit,
                    reading.corrected_value, *detail_fields, reading.criterion,
                    _STATUS_LABELS.get(reading.outcome, reading.outcome),
                    run.source_file, reading.sheet_name,
                    "; ".join(f"{role}: {address}" for role, address in reading.source_cells if address),
                    run.source_sha256, run.review_id, run.version, run.request_id, run.source_id,
                    run.baseline_review_id, run.completion_id,
                )
                _append_evidence_text(sheet, (*step_fields, *run_fields, *reading_fields))
    sheet.freeze_panes = f"E{header_row + 1}"
    sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{sheet.max_row}"
    detail_widths = (19, 19, 23, 24, 52) if is_cr else (18,)
    set_column_widths(sheet, (18, 12, 20, 26, 13, 18, 21, 14, 22, 24, 36,
                              15, 17, 13, 13, 18, 12, 17, 13, 19, *detail_widths,
                              26, 18, 28, 18, 32, 35, 30, 16, 30, 30, 30, 30))
    sheet.sheet_view.showGridLines = False
    for row in sheet.iter_rows(min_row=header_row + 1):
        for cell in row:
            cell.alignment = Alignment(vertical="top")


def _append_evidence_text(sheet, values) -> None:
    row = sheet.max_row + 1 if sheet["A1"].value is not None else 1
    for column, value in enumerate(values, 1):
        if value is not None:
            # Uploaded source labels, numbers and reviewer text remain literal.
            cell = sheet.cell(row, column, str(value))
            cell.data_type = "s"



def _sheet_name(value: str, used: set[str]) -> str:
    import re

    base = re.sub(r"[\\/*?:\[\]]+", "_", value.strip())[:31] or "Points"
    candidate = base
    suffix = 2
    existing = {name.casefold() for name in used}
    while candidate.casefold() in existing:
        tail = f"_{suffix}"
        candidate = f"{base[:31 - len(tail)]}{tail}"
        suffix += 1
    return candidate


def _number_stored_as_text_warning_ranges(workbook: Workbook) -> dict[str, str]:
    ranges: dict[str, str] = {}
    for sheet_index, sheet in enumerate(workbook.worksheets, start=1):
        sn_columns = [
            column
            for column in range(1, sheet.max_column + 1)
            if sheet.cell(9, column).value == "S/N"
        ]
        if not sn_columns or sheet.max_row < 10:
            continue
        ranges[f"xl/worksheets/sheet{sheet_index}.xml"] = " ".join(
            f"{get_column_letter(column)}10:{get_column_letter(column)}{sheet.max_row}"
            for column in sn_columns
        )
    return ranges


def _suppress_number_stored_as_text_warnings(
    target: Path,
    warning_ranges: dict[str, str],
) -> None:
    if not warning_ranges:
        return
    descriptor, temporary_name = mkstemp(
        dir=target.parent,
        prefix=f".{target.stem}-",
        suffix=target.suffix,
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with ZipFile(target, "r") as source, ZipFile(
            temporary,
            "w",
            compression=ZIP_DEFLATED,
        ) as destination:
            destination.comment = source.comment
            for member in source.infolist():
                payload = source.read(member.filename)
                sqref = warning_ranges.get(member.filename)
                if sqref is not None:
                    payload = _insert_number_stored_as_text_ignored_error(payload, sqref)
                destination.writestr(member, payload)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _insert_number_stored_as_text_ignored_error(sheet_xml: bytes, sqref: str) -> bytes:
    ignored_errors = (
        f'<ignoredErrors><ignoredError sqref="{sqref}" '
        'numberStoredAsText="1"/></ignoredErrors>'
    ).encode("utf-8")
    tail_markers = (
        b"<smartTags",
        b"<drawing",
        b"<legacyDrawing",
        b"<legacyDrawingHF",
        b"<picture",
        b"<oleObjects",
        b"<controls",
        b"<webPublishItems",
        b"<tableParts",
        b"<extLst",
        b"</worksheet>",
    )
    positions = [position for marker in tail_markers if (position := sheet_xml.find(marker)) >= 0]
    if not positions:
        raise ValueError("Generated worksheet XML has no valid ignored-errors insertion point.")
    insert_at = min(positions)
    return sheet_xml[:insert_at] + ignored_errors + sheet_xml[insert_at:]
