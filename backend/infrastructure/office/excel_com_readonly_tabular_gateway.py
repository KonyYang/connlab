"""Read legacy `.xls` tables through one owned read-only Excel COM session."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Protocol

import xlrd

from backend.infrastructure.office.models import ExcelStructureProbeResult
from backend.infrastructure.office.models import ExcelTabularReadResult
from backend.infrastructure.office.excel_tabular_layout import (
    ExcelTabularLayout,
    ExcelTabularLayoutError,
    map_explicit_layout_rows,
    normalized_sheet_name,
)
from backend.infrastructure.office.office_lifecycle import ExcelWorkbookHandle
from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable

MAX_XLS_USED_RANGE_ROWS = 65_536
MAX_XLS_USED_RANGE_COLUMNS = 256
MAX_XLS_USED_RANGE_CELLS = 1_000_000


class ExternalExcelTabularGatewayError(ValueError):
    """Base error mapped by the existing external-resource API to HTTP 400."""


class UnsupportedExternalExcelTabularFormatError(ExternalExcelTabularGatewayError):
    """Raised for a file suffix outside the tabular read contract."""


class LegacyExcelComUnavailableError(ExternalExcelTabularGatewayError):
    """Raised when the Windows Excel COM runtime is unavailable."""


class LegacyExcelReadOnlyOpenError(ExternalExcelTabularGatewayError):
    """Raised when Excel cannot open a legacy workbook read-only."""


class LegacyExcelRangeError(ExternalExcelTabularGatewayError):
    """Raised before reading an invalid or oversized UsedRange."""


class LegacyExcelReadError(ExternalExcelTabularGatewayError):
    """Raised when a legacy workbook cannot be read deterministically."""


class LegacyExcelCleanupError(ExternalExcelTabularGatewayError):
    """Raised when a successful read cannot cleanly release Excel."""


def read_first_rows(
    path: Path, include: Callable[[str], bool], columns: int,
) -> dict[str, tuple[object, ...]]:
    """Read absolute cells from row 1, independent of Excel's UsedRange origin."""
    from openpyxl import load_workbook

    result: dict[str, tuple[object, ...]] = {}
    try:
        if path.suffix.lower() == ".xls":
            book = xlrd.open_workbook(str(path), on_demand=True)
            try:
                for name in book.sheet_names():
                    if include(name):
                        sheet = book.sheet_by_name(name)
                        result[name] = tuple(sheet.row_values(0, 0, columns)) if sheet.nrows else ()
            finally:
                book.release_resources()
        else:
            with path.open("rb") as stream:
                workbook = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
                try:
                    for worksheet in workbook.worksheets:
                        if include(worksheet.title):
                            rows = worksheet.iter_rows(min_row=1, max_row=1, min_col=1,
                                                       max_col=columns, values_only=True)
                            result[worksheet.title] = next(rows, ())
                finally:
                    workbook.close()
    except OSError:
        raise
    except Exception as exc:
        # Do not expose parser diagnostics or cell contents in the operator message.
        raise ExternalExcelTabularGatewayError(
            "Cannot read the workbook headers. Choose a readable original .xls or .xlsx file."
        ) from exc
    return result


class ExcelReadonlyLifecyclePort(Protocol):
    """Narrow lifecycle dependency used by the legacy tabular reader."""

    def open_excel_workbook(
        self,
        path: Path,
        modify_password: str | None = None,
        read_only: bool = False,
    ) -> ExcelWorkbookHandle: ...


class ExcelComReadonlyTabularGateway:
    """Read `.xls` worksheets without Save, conversion, or source mutation."""

    def __init__(self, lifecycle: ExcelReadonlyLifecyclePort) -> None:
        self._lifecycle = lifecycle

    def probe_structure(
        self,
        source_path: Path,
        *,
        expected_headers: tuple[str, ...],
        expected_date_headers: tuple[str, ...] = (),
        expected_sheet_names: tuple[str, ...] = (),
        expected_sheet_name_patterns: tuple[str, ...] = (),
        layout: ExcelTabularLayout | None = None,
    ) -> ExcelStructureProbeResult:
        path = self._validated_path(source_path)
        sheet_names, sheets = self._read_matching_sheets(
            path,
            expected_sheet_names,
            expected_sheet_name_patterns,
            normalize_exact=bool(layout and layout.require_unique_sheet_match),
        )
        if layout:
            return _probe_explicit_layout(
                path, sheet_names, sheets, expected_headers, expected_date_headers, layout
            )
        observed: list[str] = []
        for _name, rows in sheets:
            observed.extend(_first_non_empty_row(rows))
        normalized = {_normalize_header(value) for value in observed}
        missing = tuple(
            value for value in expected_headers if _normalize_header(value) not in normalized
        )
        missing_dates = tuple(
            value
            for value in expected_date_headers
            if _normalize_header(value) not in normalized
        )
        failure = _probe_failure(sheets, missing, missing_dates)
        return ExcelStructureProbeResult(
            workbook_path=path,
            sheet_names=sheet_names,
            matched_sheet_names=tuple(name for name, _rows in sheets),
            observed_headers=tuple(dict.fromkeys(observed)),
            missing_headers=missing,
            missing_date_headers=missing_dates,
            valid=failure is None,
            failure_reason=failure,
        )

    def read_tabular_rows(
        self,
        source_path: Path,
        *,
        expected_headers: tuple[str, ...],
        expected_sheet_names: tuple[str, ...] = (),
        expected_sheet_name_patterns: tuple[str, ...] = (),
        layout: ExcelTabularLayout | None = None,
        prefer_offline: bool = False,
    ) -> ExcelTabularReadResult:
        path = self._validated_path(source_path)
        _sheet_names, sheets = self._read_matching_sheets(
            path,
            expected_sheet_names,
            expected_sheet_name_patterns,
            normalize_exact=bool(layout and layout.require_unique_sheet_match),
            prefer_offline=prefer_offline,
        )
        if not sheets:
            raise LegacyExcelReadError("No worksheet matched the expected sheet rules.")
        if layout:
            if layout.require_unique_sheet_match and len(sheets) != 1:
                raise LegacyExcelReadError(
                    "Configured worksheet must match exactly one sheet."
                )
            collected: list[dict[str, str]] = []
            headers: tuple[str, ...] = ()
            try:
                for sheet_name, rows in sheets:
                    headers, mapped = map_explicit_layout_rows(
                        rows, sheet_name=sheet_name, layout=layout
                    )
                    collected.extend(mapped)
            except ExcelTabularLayoutError as exc:
                raise LegacyExcelReadError(str(exc)) from exc
            if not collected:
                raise LegacyExcelReadError(
                    "Configured worksheet has no nonblank data rows."
                )
            return ExcelTabularReadResult(
                workbook_path=path,
                matched_sheet_names=tuple(name for name, _rows in sheets),
                headers=headers,
                rows=tuple(collected),
            )
        normalized_headers = [_normalize_header(value) for value in expected_headers]
        matched: list[str] = []
        collected: list[dict[str, str]] = []
        for sheet_name, rows in sheets:
            header_row = _first_non_empty_row(rows)
            index_map = _header_index_map(header_row, normalized_headers)
            if index_map is None:
                continue
            matched.append(sheet_name)
            for row in rows:
                if not any(row) or _row_is_header(row, header_row):
                    continue
                mapped = {
                    header: row[index] if index < len(row) else ""
                    for header, index in zip(expected_headers, index_map, strict=True)
                }
                if any(mapped.values()):
                    mapped["__sheet_name"] = sheet_name
                    collected.append(mapped)
        if not matched:
            raise LegacyExcelReadError("Expected headers were not found.")
        return ExcelTabularReadResult(
            workbook_path=path,
            matched_sheet_names=tuple(matched),
            headers=tuple(expected_headers),
            rows=tuple(collected),
        )

    def _validated_path(self, source_path: Path) -> Path:
        path = Path(source_path)
        if not path.is_file():
            raise FileNotFoundError(f"Excel workbook does not exist: {path}")
        if path.suffix.lower() != ".xls":
            raise UnsupportedExternalExcelTabularFormatError(
                f"Expected a legacy Excel file (.xls): {path}"
            )
        return path

    def _read_matching_sheets(
        self,
        path: Path,
        expected_names: tuple[str, ...],
        expected_patterns: tuple[str, ...],
        normalize_exact: bool = False,
        prefer_offline: bool = False,
    ) -> tuple[tuple[str, ...], list[tuple[str, list[list[str]]]]]:
        if prefer_offline:
            try:
                return _read_xlrd_matching_sheets(
                    path, expected_names, expected_patterns, normalize_exact=normalize_exact,
                )
            except LegacyExcelReadOnlyOpenError:
                # Only an unsupported/open failure may fall back to Excel; data limits remain errors.
                pass
        try:
            handle = self._lifecycle.open_excel_workbook(
                path, modify_password=None, read_only=True
            )
        except OfficeAutomationUnavailable as exc:
            return _read_xlrd_matching_sheets(
                path,
                expected_names,
                expected_patterns,
                normalize_exact=normalize_exact,
                com_error=exc,
            )
        except Exception as exc:
            return _read_xlrd_matching_sheets(
                path,
                expected_names,
                expected_patterns,
                normalize_exact=normalize_exact,
                com_error=exc,
            )

        try:
            result = _read_workbook_sheets(
                handle.workbook, expected_names, expected_patterns, normalize_exact
            )
        except ExternalExcelTabularGatewayError as primary:
            _close_after_primary(handle, primary)
            raise
        except Exception as exc:
            primary = LegacyExcelReadError(
                f"Unable to read legacy .xls workbook: {_summary(exc)}"
            )
            _close_after_primary(handle, primary)
            raise primary from exc
        try:
            handle.close(save_changes=False)
        except Exception as exc:
            raise LegacyExcelCleanupError(
                f"Legacy .xls read completed but cleanup failed: {_summary(exc)}"
            ) from exc
        return result


def _read_workbook_sheets(
    workbook: object,
    expected_names: tuple[str, ...],
    expected_patterns: tuple[str, ...],
    normalize_exact: bool = False,
) -> tuple[tuple[str, ...], list[tuple[str, list[list[str]]]]]:
    worksheets = workbook.Worksheets
    count = _count_value(worksheets.Count, "worksheet")
    exact, patterns = _sheet_matching_rules(
        expected_names, expected_patterns, normalize_exact=normalize_exact
    )
    names: list[str] = []
    matched: list[tuple[str, list[list[str]]]] = []
    for index in range(1, count + 1):
        sheet = worksheets.Item(index)
        name = str(sheet.Name)
        names.append(name)
        if _sheet_matches(name, exact, patterns, normalize_exact=normalize_exact):
            matched.append((name, _read_used_range(sheet, name)))
        sheet = None
    worksheets = None
    return tuple(names), matched


def _read_xlrd_matching_sheets(
    path: Path,
    expected_names: tuple[str, ...],
    expected_patterns: tuple[str, ...],
    *,
    normalize_exact: bool,
    com_error: Exception | None = None,
) -> tuple[tuple[str, ...], list[tuple[str, list[list[str]]]]]:
    """Read saved legacy workbook values without starting Excel."""
    try:
        workbook = xlrd.open_workbook(str(path), on_demand=True)
    except Exception as fallback_error:
        if com_error is None:
            raise LegacyExcelReadOnlyOpenError(
                f"Unable to open legacy .xls workbook with xlrd: {_summary(fallback_error)}"
            ) from fallback_error
        if isinstance(com_error, OfficeAutomationUnavailable):
            raise LegacyExcelComUnavailableError(
                "Legacy .xls reading requires Microsoft Excel COM and pywin32 on Windows; "
                f"the xlrd fallback also failed: {_summary(fallback_error)}"
            ) from fallback_error
        raise LegacyExcelReadOnlyOpenError(
            "Unable to open legacy .xls workbook read-only through Excel COM "
            f"({_summary(com_error)}) or the xlrd fallback ({_summary(fallback_error)})."
        ) from fallback_error

    try:
        exact, patterns = _sheet_matching_rules(
            expected_names, expected_patterns, normalize_exact=normalize_exact
        )
        count = _count_value(workbook.nsheets, "worksheet")
        names: list[str] = []
        matched: list[tuple[str, list[list[str]]]] = []
        for index in range(count):
            sheet = workbook.sheet_by_index(index)
            name = str(sheet.name)
            names.append(name)
            if _sheet_matches(name, exact, patterns, normalize_exact=normalize_exact):
                matched.append((name, _read_xlrd_sheet(sheet, name, workbook.datemode)))
        return tuple(names), matched
    except ExternalExcelTabularGatewayError:
        raise
    except Exception as exc:
        raise LegacyExcelReadError(
            f"Unable to read legacy .xls workbook with xlrd fallback: {_summary(exc)}"
        ) from exc
    finally:
        workbook.release_resources()


def _sheet_matching_rules(
    expected_names: tuple[str, ...],
    expected_patterns: tuple[str, ...],
    *,
    normalize_exact: bool,
) -> tuple[set[str], list[re.Pattern[str]]]:
    exact = {
        normalized_sheet_name(name) if normalize_exact else name.lower()
        for name in expected_names
    }
    return exact, [re.compile(value, re.IGNORECASE) for value in expected_patterns]


def _sheet_matches(
    name: str,
    exact: set[str],
    patterns: list[re.Pattern[str]],
    *,
    normalize_exact: bool,
) -> bool:
    if not exact and not patterns:
        return True
    candidate = normalized_sheet_name(name) if normalize_exact else name.lower()
    return candidate in exact or any(pattern.fullmatch(name) for pattern in patterns)


def _read_xlrd_sheet(sheet: object, sheet_name: str, datemode: int) -> list[list[str]]:
    rows = _count_value(sheet.nrows, "row")
    columns = _count_value(sheet.ncols, "column")
    if rows > MAX_XLS_USED_RANGE_ROWS:
        raise LegacyExcelRangeError(f"Worksheet {sheet_name!r} exceeds 65,536 rows.")
    if columns > MAX_XLS_USED_RANGE_COLUMNS:
        raise LegacyExcelRangeError(f"Worksheet {sheet_name!r} exceeds 256 columns.")
    if rows * columns > MAX_XLS_USED_RANGE_CELLS:
        raise LegacyExcelRangeError(f"Worksheet {sheet_name!r} exceeds 1,000,000 cells.")
    return [
        [
            _xlrd_cell_text(sheet, sheet_name, row_index, column_index, datemode)
            for column_index in range(columns)
        ]
        for row_index in range(rows)
    ]


def _xlrd_cell_text(
    sheet: object,
    sheet_name: str,
    row_index: int,
    column_index: int,
    datemode: int,
) -> str:
    value = sheet.cell_value(row_index, column_index)
    if sheet.cell_type(row_index, column_index) == xlrd.XL_CELL_DATE:
        try:
            value = xlrd.xldate_as_datetime(value, datemode)
        except Exception as exc:
            raise LegacyExcelReadError(
                f"Invalid Excel date at {sheet_name}!R{row_index + 1}C{column_index + 1}: "
                f"{_summary(exc)}"
            ) from exc
    return _cell_text(value, sheet_name, row_index + 1, column_index + 1)


def _probe_explicit_layout(
    path: Path,
    sheet_names: tuple[str, ...],
    sheets: list[tuple[str, list[list[str]]]],
    expected_headers: tuple[str, ...],
    expected_date_headers: tuple[str, ...],
    layout: ExcelTabularLayout,
) -> ExcelStructureProbeResult:
    if layout.require_unique_sheet_match and len(sheets) != 1:
        return ExcelStructureProbeResult(
            workbook_path=path,
            sheet_names=sheet_names,
            matched_sheet_names=tuple(name for name, _rows in sheets),
            observed_headers=(),
            missing_headers=expected_headers,
            missing_date_headers=expected_date_headers,
            valid=False,
            failure_reason="Configured worksheet must match exactly one sheet.",
        )
    observed: tuple[str, ...] = ()
    matched: list[str] = []
    failure: str | None = None
    try:
        for sheet_name, rows in sheets:
            observed, mapped = map_explicit_layout_rows(
                rows, sheet_name=sheet_name, layout=layout
            )
            matched.append(sheet_name)
            if not mapped:
                failure = "Configured worksheet has no nonblank data rows."
    except ExcelTabularLayoutError as exc:
        failure = str(exc)
    return ExcelStructureProbeResult(
        workbook_path=path,
        sheet_names=sheet_names,
        matched_sheet_names=tuple(matched),
        observed_headers=observed,
        missing_headers=() if failure is None else expected_headers,
        missing_date_headers=() if failure is None else expected_date_headers,
        valid=failure is None,
        failure_reason=failure,
    )


def _read_used_range(sheet: object, sheet_name: str) -> list[list[str]]:
    used_range = sheet.UsedRange
    rows = _count_value(used_range.Rows.Count, "row")
    columns = _count_value(used_range.Columns.Count, "column")
    if rows > MAX_XLS_USED_RANGE_ROWS:
        raise LegacyExcelRangeError(f"Worksheet {sheet_name!r} exceeds 65,536 rows.")
    if columns > MAX_XLS_USED_RANGE_COLUMNS:
        raise LegacyExcelRangeError(f"Worksheet {sheet_name!r} exceeds 256 columns.")
    if rows * columns > MAX_XLS_USED_RANGE_CELLS:
        raise LegacyExcelRangeError(f"Worksheet {sheet_name!r} exceeds 1,000,000 cells.")
    if rows == 0 or columns == 0:
        return []
    try:
        raw = used_range.Value
    except Exception as exc:
        if not _is_com_read_compatibility_error(exc):
            raise LegacyExcelReadError(
                f"Unable to read worksheet {sheet_name!r} UsedRange.Value: "
                f"{_summary(exc)}"
            ) from exc
        try:
            raw = used_range.Value2
        except Exception as fallback_error:
            raise LegacyExcelReadError(
                f"Unable to read worksheet {sheet_name!r} UsedRange.Value2: "
                f"{_summary(fallback_error)}"
            ) from fallback_error
    matrix = _coerce_matrix(raw, rows, columns)
    raw = None
    used_range = None
    return [
        [_cell_text(value, sheet_name, row_index, column_index) for column_index, value in enumerate(row, 1)]
        for row_index, row in enumerate(matrix, 1)
    ]


def _count_value(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LegacyExcelRangeError(f"Invalid Excel UsedRange {label} count: {value!r}")
    return value


def _coerce_matrix(raw: object, rows: int, columns: int) -> tuple[tuple[object, ...], ...]:
    if rows == 1 and columns == 1 and not _sequence(raw):
        return ((raw,),)
    if not _sequence(raw):
        raise LegacyExcelReadError("Excel UsedRange value shape does not match its dimensions.")
    outer = tuple(raw)  # type: ignore[arg-type]
    if len(outer) == rows and all(_sequence(value) for value in outer):
        matrix = tuple(tuple(value) for value in outer)  # type: ignore[arg-type]
    elif rows == 1 and len(outer) == columns:
        matrix = (outer,)
    elif columns == 1 and len(outer) == rows:
        matrix = tuple((value,) for value in outer)
    else:
        raise LegacyExcelReadError("Excel UsedRange value shape does not match its dimensions.")
    if any(len(row) != columns for row in matrix):
        raise LegacyExcelReadError("Excel UsedRange value shape does not match its dimensions.")
    return matrix


def _sequence(value: object) -> bool:
    return isinstance(value, (tuple, list))


def _is_com_read_compatibility_error(exc: Exception) -> bool:
    """Recognize pywin32 COM read errors without importing the optional runtime."""
    error_type = type(exc)
    return error_type.__module__ == "pywintypes" and error_type.__name__ == "com_error"


def _cell_text(value: object, sheet: str, row: int, column: int) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (float, Decimal)):
        if not math.isfinite(float(value)):
            raise LegacyExcelReadError(
                f"Unsupported value at {sheet}!R{row}C{column}: non-finite number."
            )
        text = format(Decimal(str(value)), "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    raise LegacyExcelReadError(
        f"Unsupported value at {sheet}!R{row}C{column}: {type(value).__name__}."
    )


def _first_non_empty_row(rows: list[list[str]]) -> list[str]:
    for row in rows:
        cleaned = [value.strip() for value in row if value.strip()]
        if cleaned:
            return cleaned
    return []


def _normalize_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _header_index_map(header_row: list[str], normalized: list[str]) -> list[int] | None:
    available = [_normalize_header(value) for value in header_row]
    try:
        return [available.index(value) for value in normalized]
    except ValueError:
        return None


def _row_is_header(row: list[str], header_row: list[str]) -> bool:
    return [_normalize_header(value) for value in row[: len(header_row)]] == [
        _normalize_header(value) for value in header_row
    ]


def _probe_failure(
    sheets: list[tuple[str, list[list[str]]]],
    missing: tuple[str, ...],
    missing_dates: tuple[str, ...],
) -> str | None:
    if not sheets:
        return "No worksheet matched the expected sheet rules."
    if missing:
        return f"Missing required headers: {', '.join(missing)}"
    if missing_dates:
        return f"Missing required date headers: {', '.join(missing_dates)}"
    return None


def _close_after_primary(handle: ExcelWorkbookHandle, primary: Exception) -> None:
    try:
        handle.close(save_changes=False)
    except Exception as cleanup_error:
        primary.add_note(f"Cleanup warning: {_summary(cleanup_error)}")


def _summary(exc: Exception) -> str:
    return (" ".join(str(exc).split()) or exc.__class__.__name__)[:240]
