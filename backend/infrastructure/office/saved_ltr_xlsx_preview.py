"""Read the saved values for one LTR comparison without starting Excel."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook


_LITERAL_CELL_TYPES = frozenset({"n", "s", "inlineStr", "b"})


class SavedLtrXlsxPreviewUnavailable(ValueError):
    """The saved XLSX values cannot reproduce the Excel preview."""


@dataclass(frozen=True, slots=True)
class SavedLtrXlsxPreview:
    """Hold only rows with a DL value from the requested annual sheet."""

    rows: dict[int, tuple[object, ...]]
    excel_required_rows: frozenset[int]

    def read_ltr_number_cells(self, sheet_name: str) -> tuple[tuple[int, object], ...]:
        return tuple((row_number, values[3]) for row_number, values in self.rows.items())

    def read_registration_row(self, sheet_name: str, row_number: int) -> tuple[object, ...]:
        if row_number in self.excel_required_rows:
            raise SavedLtrXlsxPreviewUnavailable
        return self.rows[row_number]


def read_saved_ltr_xlsx_preview(path: Path, sheet_name: str) -> SavedLtrXlsxPreview:
    """Scan the annual sheet once and require Excel for ambiguous cell values."""
    rows: dict[int, tuple[object, ...]] = {}
    excel_required_rows: set[int] = set()
    try:
        original = path.stat()
        with path.open("rb") as stream:
            # Inspect cell types so missing or stale formula caches cannot hide a DL
            # or supply a comparison value different from the Excel read.
            workbook = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
            try:
                sheet = workbook[sheet_name]
                # Some publishers save an inaccurate used-range dimension.
                sheet.reset_dimensions()
                for row_number, cells in enumerate(sheet.iter_rows(min_row=2, max_col=17), start=2):
                    dl_cell = cells[3]
                    if dl_cell.data_type not in _LITERAL_CELL_TYPES:
                        raise SavedLtrXlsxPreviewUnavailable
                    if dl_cell.value is None:
                        continue
                    rows[row_number] = tuple(cell.value for cell in cells)
                    if any(cell.data_type not in _LITERAL_CELL_TYPES for cell in cells):
                        excel_required_rows.add(row_number)
            finally:
                workbook.close()
        if _file_version(original) != _file_version(path.stat()):
            raise SavedLtrXlsxPreviewUnavailable
    except SavedLtrXlsxPreviewUnavailable:
        raise
    except Exception as exc:
        # File locks, encrypted packages and parser errors retain the COM behavior.
        raise SavedLtrXlsxPreviewUnavailable from exc
    return SavedLtrXlsxPreview(rows, frozenset(excel_required_rows))


def _file_version(stat: os.stat_result) -> tuple[int, int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
