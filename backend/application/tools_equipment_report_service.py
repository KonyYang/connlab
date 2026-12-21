"""Update an uploaded report copy without project authority or publication."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import partial
from hashlib import file_digest
from pathlib import Path

from backend.application.current_report_update_service import EquipmentReportWriter
from backend.application.equipment_report_update_service import (
    EQUIPMENT_IDS_HELP, EquipmentCatalogReader, EquipmentSelectionError, EquipmentSourceReader,
    equipment_date_has_month_precision, resolve_equipment_rows,
)
from backend.application.external_excel_read_service import ExternalExcelReadError, ExternalExcelReadNotFoundError
from backend.application.tools_service import ToolsError
from backend.domain.report_authoring import ReportAuthoringConflict


@dataclass(frozen=True, slots=True)
class ToolsEquipmentReportResult:
    output_path: Path
    statistics: dict[str, object]
    revalidate_catalog: Callable[[], None] | None = None


class ToolsEquipmentReportService:
    def __init__(
        self, *, source_reader: EquipmentSourceReader,
        catalog_reader: EquipmentCatalogReader,
        report_writer: EquipmentReportWriter,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._source_reader = source_reader
        self._catalog_reader = catalog_reader
        self._writer = report_writer
        self._today = today

    def catalog_for_review(self):
        tracked = {}
        path, catalog = self._read_catalog(tracked)
        _require_unchanged(tracked)
        return catalog.rows, tracked[path], self._today()

    def update(
        self, *, source_path: Path, output_path: Path,
        equipment_path: Path | None = None,
        references_text: str | None = None,
        report_ids: tuple[str, ...] | None = None,
        catalog_sha256: str | None = None,
        replace_reviewed: bool = False,
        equipment_rows: list[dict] | None = None,
        catalog_period: str | None = None,
    ) -> ToolsEquipmentReportResult:
        source, output = Path(source_path), Path(output_path)
        if source.suffix.lower() != ".docx" or not source.is_file():
            raise ToolsError("Select an Internal Report .docx with an Equipment List table.")
        if output.suffix.lower() != ".docx" or output.resolve() == source.resolve() or output.exists():
            raise ToolsError("The updated report must be a new .docx copy.")
        has_text = bool(references_text and references_text.strip())
        if (equipment_path and has_text) or (report_ids is not None and (equipment_path or has_text)):
            raise ToolsError("Choose EquipmentID.docx or enter equipment IDs, not both.")
        if not equipment_path and not has_text and report_ids is None:
            raise ToolsError(f"Choose EquipmentID.docx or enter equipment IDs. {EQUIPMENT_IDS_HELP}")
        output.parent.mkdir(parents=True, exist_ok=True)
        tracked = {source: _sha256(source)}
        references = report_ids if report_ids is not None else self._selection(output, equipment_path, references_text, tracked)
        catalog_path, rows, review_notes = None, [], {}
        if equipment_rows is not None:
            from backend.application.report_authoring.equipment_review import needs_catalog, reviewed_rows
            if report_ids is None or replace_reviewed:
                raise ToolsError("Use individual choices or an equipment ID list.")
            catalog_rows = ()
            if needs_catalog(report_ids, equipment_rows):
                catalog_path, catalog = self._read_catalog(tracked)
                if tracked[catalog_path] != catalog_sha256:
                    raise ReportAuthoringConflict("The calibration workbook changed. Check equipment again.")
                catalog_rows = catalog.rows
            rows, review_notes = reviewed_rows(
                source, references, equipment_rows, catalog_rows, today=self._today(), catalog_period=catalog_period,
            )
        elif references:
            catalog_path, catalog = self._read_catalog(tracked)
            if report_ids is not None and (catalog_sha256 or replace_reviewed) and tracked[catalog_path] != catalog_sha256:
                raise ReportAuthoringConflict("The calibration workbook changed. Check equipment again.")
            today = self._today()
            if report_ids is not None:
                from backend.application.report_authoring.equipment_review import working_rows
                rows, review_notes = working_rows(source, references, catalog.rows, today=today,
                                                  replace_reviewed=replace_reviewed)
            else:
                rows, _warnings = resolve_equipment_rows(references, catalog.rows, today=today)
        _require_unchanged(tracked)
        try:
            write_options = {"allow_empty": True} if report_ids == () else {}
            result = self._writer.synchronize_equipment_list(
                source_path=source, output_path=output, rows=tuple(rows), **write_options,
            )
            if Path(result).resolve() != output.resolve() or not output.is_file() or not output.stat().st_size:
                raise ToolsError("The updated report could not be prepared. Retry the update.")
            if catalog_path is not None and Path(self._catalog_reader.read_equipment_calibrations().resource_path) != catalog_path:
                raise ToolsError("The configured equipment workbook changed. Retry the update.")
            _require_unchanged(tracked)
        except Exception:
            output.unlink(missing_ok=True)
            raise
        statistics = {
            "filled": len(rows),
            "unmatched": [row.source_reference for row in rows if row.status == "unmatched"],
            "incomplete": [row.source_reference for row in rows if row.status == "incomplete"],
            "expired": [row.source_reference for row in rows if row.expired],
        }
        revalidate_catalog = None
        if report_ids is not None:
            statistics["cell_issues"] = _report_cell_issues(rows, explicit=equipment_rows is not None)
            if review_notes:
                statistics["calibration_notes"] = review_notes
            if catalog_path is not None:
                statistics["catalog_sha256"] = tracked[catalog_path]
                revalidate_catalog = partial(self._require_current_catalog, catalog_path, tracked[catalog_path])
        return ToolsEquipmentReportResult(output, statistics, revalidate_catalog)

    def _require_current_catalog(self, path, checksum):
        try:
            current = Path(self._catalog_reader.read_equipment_calibrations().resource_path)
            if current == path and _sha256(current) == checksum:
                return
        except (LookupError, OSError, RuntimeError, ValueError) as exc:
            raise ToolsError("The calibration workbook became unavailable during the update. Retry.") from exc
        raise ToolsError("The calibration workbook changed during the update. Retry.")

    def _selection(self, output, equipment_path, references_text, tracked):
        if equipment_path is None:
            # The API supplies a per-request output directory, never a project folder.
            equipment_path = output.parent / "EquipmentID.docx"
            self._source_reader.save_missing(equipment_path, references_text=references_text)
        equipment_path = Path(equipment_path)
        if output.resolve() == equipment_path.resolve():
            raise ToolsError("The updated report must not replace the equipment selection.")
        try:
            tracked[equipment_path] = _sha256(equipment_path)
            selection = self._source_reader.read(equipment_path)
        except EquipmentSelectionError as exc:
            raise ToolsError(f"{exc} Choose the corrected document and retry the update.") from exc
        except OSError as exc:
            raise ToolsError(
                "ConnLab could not read EquipmentID.docx. Open the original in Word, save a local .docx copy, and select it again."
            ) from exc
        if not selection.references:
            raise ToolsError(f"EquipmentID.docx contains no equipment IDs. Open it in Word. {EQUIPMENT_IDS_HELP}")
        return selection.references

    def _read_catalog(self, tracked):
        try:
            catalog = self._catalog_reader.read_equipment_calibrations()
            catalog_path = Path(catalog.resource_path)
            tracked[catalog_path] = _sha256(catalog_path)
            catalog = self._catalog_reader.read_equipment_calibrations()
            if Path(catalog.resource_path) != catalog_path:
                raise ValueError("Equipment workbook changed while reading.")
        except (ExternalExcelReadError, ExternalExcelReadNotFoundError) as exc:
            raise ToolsError(str(exc)) from exc
        except (LookupError, OSError, RuntimeError, ValueError) as exc:
            raise ToolsError(
                "ConnLab could not read the calibration workbook during the update. Open the file shown in "
                "Settings > Equipment calibration Excel in Excel on this computer, then retry."
            ) from exc
        return catalog_path, catalog


def _report_cell_issues(rows, *, explicit=False):
    fields = ("item", "manufacturer", "last_calibration", "calibration_due")
    result = {}
    for row in rows:
        if row.status != "incomplete":
            continue
        issues = {}
        for field in fields:
            value = getattr(row, field)
            if not value:
                issues[field] = ("Complete the equipment field." if explicit
                                 else "Missing or unreadable in the calibration workbook.")
            elif field in ("last_calibration", "calibration_due") and equipment_date_has_month_precision(value):
                issues[field] = "Only the year and month are recorded. Confirm the exact date."
        if issues:
            result[row.source_reference] = issues
    return result


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _require_unchanged(tracked: dict[Path, str]) -> None:
    if any(_sha256(path) != digest for path, digest in tracked.items()):
        raise ToolsError("Report, equipment selection, or calibration workbook changed. Retry the update.")
