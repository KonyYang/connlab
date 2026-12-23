"""Application Form Word COM target lookup helpers."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from backend.modules.intake.application_form_parser_patterns import SAMPLE_ALIASES

from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_FIELD_LABELS,
    APPLICATION_FORM_NEXT_ROW_FIELDS,
)


@dataclass(frozen=True, slots=True)
class ApplicationFormWordTarget:
    """Resolved Word COM target cell for one Application Form field."""

    field_key: str
    cell: object
    label: str
    location: str

    def visible_text(self) -> str:
        """Return the current target cell visible text."""
        return com_clean(getattr(getattr(self.cell, "Range", None), "Text", ""))


@dataclass(frozen=True, slots=True)
class ApplicationFormWordTargetIndex:
    """One-pass target lookup index for Application Form body fields."""

    targets: dict[str, ApplicationFormWordTarget]

    @classmethod
    def build(
        cls, document: object, *, field_keys: set[str], excluded_tables: frozenset[int] = frozenset(),
        allow_legacy_fallbacks: bool = True,
    ) -> "ApplicationFormWordTargetIndex":
        """Build a target index by scanning Word document tables once."""
        wanted = {key for key in field_keys if key in APPLICATION_FORM_FIELD_LABELS}
        targets: dict[str, ApplicationFormWordTarget] = {}
        legacy_personnel: dict[str, ApplicationFormWordTarget] = {}
        tables = com_iter(getattr(document, "Tables", None))
        for table_index, table in enumerate(tables, start=1):
            if table_index - 1 in excluded_tables:
                continue
            _collect_table_targets(table, table_index, wanted, targets, legacy_personnel)
            _collect_heading_target(table, table_index, wanted - targets.keys(), targets)
            if wanted <= targets.keys():
                break
        if allow_legacy_fallbacks and wanted & {"location", "manufacturing_site"} and not (
            {"location", "manufacturing_site"} & targets.keys()
        ):
            _collect_business_unit_location_targets(tables, wanted, targets)
        return cls(targets=(legacy_personnel | targets) if allow_legacy_fallbacks else targets)

    def target_for(self, field_key: str) -> ApplicationFormWordTarget | None:
        """Return the resolved target for a field, if present."""
        return self.targets.get(field_key)


def label_matches_aliases(value: str, aliases: tuple[str, ...]) -> bool:
    """Return true when a Word label text exactly matches a known alias."""
    normalized = normalize_label(value)
    return normalized in {normalize_label(alias) for alias in aliases}


def normalize_label(value: str) -> str:
    """Normalize Word labels for deterministic matching."""
    text = clean_word_text(value).lower().rstrip(":")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def clean_word_text(value: object) -> str:
    """Collapse Word whitespace into a single trimmed string."""
    return re.sub(r"\s+", " ", str(value or "").replace("\x07", " ")).strip()


def com_clean(value: object) -> str:
    """Clean COM Word range text into human-visible text."""
    return clean_word_text(str(value or "").replace("\r", " ").replace("\x07", " "))


def com_iter(collection: object | None) -> list[object]:
    """Return COM collection items using 1-based indexing."""
    if collection is None:
        return []
    count = int(getattr(collection, "Count", 0) or 0)
    return [collection.Item(index) for index in range(1, count + 1)]


def com_table_cell(table: object, row: int, column: int) -> object | None:
    """Return a COM table cell or None when Word rejects the coordinate."""
    try:
        return table.Cell(row, column)
    except Exception:
        return None


def com_column_count(table: object) -> int:
    """Return a COM table column count or zero when unavailable."""
    try:
        return int(getattr(getattr(table, "Columns", None), "Count", 0) or 0)
    except Exception:
        # Word rejects Columns on tables with uneven or merged cells.
        return 0


def iter_com_table_cells(table: object) -> Iterable[tuple[int, int, object]]:
    """Yield available COM table cells while tolerating merged-cell errors."""
    range_cells = getattr(getattr(table, "Range", None), "Cells", None)
    if range_cells is not None:
        for cell in com_iter(range_cells):
            yield int(cell.RowIndex), int(cell.ColumnIndex), cell
        return
    row_count = int(getattr(getattr(table, "Rows", None), "Count", 0) or 0)
    for row_index in range(1, row_count + 1):
        for column_index in range(1, com_column_count(table) + 1):
            cell = com_table_cell(table, row_index, column_index)
            if cell is not None:
                yield row_index, column_index, cell


def com_application_form_rows(table: object) -> list[list[object | None]]:
    """Return table rows with Word grid coordinates, retaining holes from merged cells."""
    rows: list[list[object | None]] = []
    for row, column, cell in iter_com_table_cells(table):
        while len(rows) < row:
            rows.append([])
        cells = rows[row - 1]
        cells.extend([None] * (column - len(cells)))
        cells[column - 1] = cell
    return rows


_FORM_LABELS = frozenset(
    normalize_label(label) for labels in APPLICATION_FORM_FIELD_LABELS.values() for label in labels
) | frozenset(normalize_label(label) for labels in SAMPLE_ALIASES.values() for label in labels) | {
    "date", "test completion date", "test complete date", "test method", "approved by", "reviewed by",
}


def is_application_form_label(value: str) -> bool:
    return normalize_label(value) in _FORM_LABELS


def application_value_is_below(field_key: str, adjacent_text: str | None) -> bool:
    """Identify categorical header columns without misreading adjacent label/value pairs."""
    return field_key in APPLICATION_FORM_NEXT_ROW_FIELDS and (
        adjacent_text is None or is_application_form_label(adjacent_text)
    )


def application_form_heading_field(heading: str) -> str | None:
    for key in ("additional_information", "post_testing_disposition"):
        if label_matches_aliases(heading, APPLICATION_FORM_FIELD_LABELS[key]):
            return key
    return None


def _collect_heading_target(table, table_index, wanted, targets) -> None:
    if not wanted & {"additional_information", "post_testing_disposition"}:
        return
    previous = getattr(getattr(table, "Range", None), "Previous", None)
    if previous is None:
        return
    heading = com_clean(previous(4, 1).Text)  # wdParagraph
    key = application_form_heading_field(heading)
    if key not in wanted:
        return
    cells = list(iter_com_table_cells(table))
    if len(cells) != 1 and key == "post_testing_disposition":
        cells = [
            (row, column, cell) for row, column, cell in cells
            if int(getattr(getattr(cell.Range, "ContentControls", None), "Count", 0) or 0) == 1
        ]
    if len(cells) == 1:
        row, column, cell = cells[0]
        targets[key] = ApplicationFormWordTarget(key, cell, heading, f"table[{table_index}].cell[{row},{column}]")


def _collect_table_targets(
    table: object,
    table_index: int,
    wanted: set[str],
    targets: dict[str, ApplicationFormWordTarget],
    legacy_personnel: dict[str, ApplicationFormWordTarget],
) -> None:
    for row_index, column_index, cell in iter_com_table_cells(table):
        if wanted <= targets.keys():
            return
        label_text = com_clean(getattr(cell.Range, "Text", ""))
        for field_key in wanted - targets.keys():
            aliases = APPLICATION_FORM_FIELD_LABELS[field_key]
            request_date = field_key == "request_date" and normalize_label(label_text) == "date"
            if request_date:
                first = com_table_cell(table, row_index, 1)
                if first is None or not label_matches_aliases(first.Range.Text, APPLICATION_FORM_FIELD_LABELS["requested_by"]):
                    continue
            elif not label_matches_aliases(label_text, aliases):
                continue
            adjacent = com_table_cell(table, row_index, column_index + 1)
            adjacent_text = None if adjacent is None else com_clean(adjacent.Range.Text)
            below = application_value_is_below(field_key, adjacent_text)
            target_row = row_index + 1 if below else row_index
            target_column = column_index if below else column_index + 1
            target_cell = com_table_cell(table, target_row, target_column) if below else adjacent
            if target_cell is None or is_application_form_label(target_cell.Range.Text):
                continue
            target = ApplicationFormWordTarget(
                field_key=field_key,
                cell=target_cell,
                label=label_text,
                location=f"table[{table_index}].cell[{target_row},{target_column}]",
            )
            if normalize_label(label_text) == "tested by":
                if normalize_label(target_cell.Range.Text) != "date":
                    legacy_personnel.setdefault(field_key, target)
            else:
                targets[field_key] = target


def _collect_business_unit_location_targets(
    tables: list[object],
    wanted: set[str],
    targets: dict[str, ApplicationFormWordTarget],
) -> None:
    for table_index, table in enumerate(tables, start=1):
        if com_column_count(table) != 6:
            continue
        target = _find_location_in_business_unit_table(table, table_index)
        if target is None:
            continue
        for field_key in ("location", "manufacturing_site"):
            if field_key in wanted and field_key not in targets:
                targets[field_key] = ApplicationFormWordTarget(
                    field_key=field_key,
                    cell=target.cell,
                    label=target.label,
                    location=target.location,
                )
        return


def _find_location_in_business_unit_table(
    table: object,
    table_index: int,
) -> ApplicationFormWordTarget | None:
    if com_column_count(table) != 6:
        return None
    for row_index, column_index, cell in iter_com_table_cells(table):
        label_text = com_clean(getattr(cell.Range, "Text", ""))
        if not label_matches_aliases(label_text, ("business unit", "bu")):
            continue
        row_values: list[tuple[int, object, str]] = []
        for target_column in range(column_index + 1, com_column_count(table) + 1):
            target_cell = com_table_cell(table, row_index, target_column)
            if target_cell is None:
                continue
            visible = com_clean(getattr(target_cell.Range, "Text", ""))
            if visible:
                row_values.append((target_column, target_cell, visible))
        if len(row_values) < 2:
            continue
        target_column, target_cell, _visible = row_values[-1]
        return ApplicationFormWordTarget(
            field_key="location",
            cell=target_cell,
            label="Business Unit row site",
            location=f"table[{table_index}].cell[{row_index},{target_column}]",
        )
    return None
